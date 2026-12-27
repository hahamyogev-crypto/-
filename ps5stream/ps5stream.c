// SPDX-License-Identifier: AGPL-3.0-only
// Small Remote Play client on top of chiaki-ng's library.
//   ps5stream register   stdin: "<host> <account id base64> <pin>"
//   ps5stream stream     stdin: "<host> <regist key> <rp key hex> <account id base64> <720|1080>"
//                        later lines on stdin: "pin 1234" (console passcode), "idr" (new key frame), "stop"
// stdout: packets of  type(1) length(4, little endian) payload.  'V' = H.264 frame,
//         'A' = 48 kHz stereo s16 sound, 'J' = JSON event.  LOCAL_AUDIO=1 also plays the sound here
#include <chiaki/base64.h>
#include <chiaki/controller.h>
#include <chiaki/opusdecoder.h>
#include <chiaki/regist.h>
#include <chiaki/session.h>

#include <SDL.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static pthread_mutex_t out_mutex = PTHREAD_MUTEX_INITIALIZER;
static atomic_bool done;

static bool write_all(const uint8_t *p, size_t n)
{
	while(n)
	{
		ssize_t r = write(STDOUT_FILENO, p, n);
		if(r <= 0)
			return false;
		p += r;
		n -= (size_t)r;
	}
	return true;
}

static bool packet(char type, const uint8_t *a, size_t an, const uint8_t *b, size_t bn)
{
	uint32_t n = (uint32_t)(an + bn);
	uint8_t head[5] = { (uint8_t)type, n & 0xff, (n >> 8) & 0xff, (n >> 16) & 0xff, (n >> 24) & 0xff };
	pthread_mutex_lock(&out_mutex);
	bool ok = write_all(head, 5) && write_all(a, an) && write_all(b, bn);
	pthread_mutex_unlock(&out_mutex);
	if(!ok)
		done = true;
	return ok;
}

static void event(const char *fmt, ...)
{
	char buf[512];
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(buf, sizeof(buf), fmt, ap);
	va_end(ap);
	packet('J', (const uint8_t *)buf, strlen(buf), NULL, 0);
}

static void log_cb(ChiakiLogLevel level, const char *msg, void *user)
{
	(void)user;
	fprintf(stderr, "[%c] %s\n", chiaki_log_level_char(level), msg);
}

static bool account_from_b64(const char *s, uint8_t *out)
{
	size_t n = CHIAKI_PSN_ACCOUNT_ID_SIZE;
	return chiaki_base64_decode(s, strlen(s), out, &n) == CHIAKI_ERR_SUCCESS && n == CHIAKI_PSN_ACCOUNT_ID_SIZE;
}

// ---- register ----

static void regist_cb(ChiakiRegistEvent *ev, void *user)
{
	(void)user;
	if(ev->type == CHIAKI_REGIST_EVENT_TYPE_FINISHED_SUCCESS)
	{
		ChiakiRegisteredHost *h = ev->registered_host;
		char key[CHIAKI_SESSION_AUTH_SIZE + 1] = { 0 }, rp[33] = { 0 };
		memcpy(key, h->rp_regist_key, CHIAKI_SESSION_AUTH_SIZE);
		for(int i = 0; i < 16; i++)
			snprintf(rp + i * 2, 3, "%02x", h->rp_key[i]);
		for(char *c = key; *c; c++)
			if(!strchr("0123456789abcdefABCDEF", *c))
				*c = 0;
		event("{\"event\":\"registered\",\"regist_key\":\"%s\",\"rp_key\":\"%s\"}", key, rp);
	}
	else
		event("{\"event\":\"register_failed\"}");
	done = true;
}

static int do_register(ChiakiLog *log)
{
	char host[128], account[32];
	unsigned int pin;
	ChiakiRegistInfo info = { 0 };
	if(scanf("%127s %31s %u", host, account, &pin) != 3 || !account_from_b64(account, info.psn_account_id))
		return 2;
	info.target = CHIAKI_TARGET_PS5_1;
	info.host = host;
	info.pin = pin;
	ChiakiRegist regist;
	if(chiaki_regist_start(&regist, log, &info, regist_cb, NULL) != CHIAKI_ERR_SUCCESS)
		return 1;
	while(!done)
		usleep(50000);
	chiaki_regist_stop(&regist);
	chiaki_regist_fini(&regist);
	return 0;
}

// ---- stream ----

typedef struct
{
	ChiakiSession session;
	SDL_AudioDeviceID audio;
	uint32_t audio_bytes_per_sec;
	uint8_t header[512];
	size_t header_size;
	atomic_uint rumble; // left << 8 | right, bit 31 = new value
} App;

// True when the buffer holds parameter sets only (no picture data).
static bool only_headers(const uint8_t *b, size_t n)
{
	for(size_t i = 0; i + 3 < n; i++)
		if(b[i] == 0 && b[i + 1] == 0 && b[i + 2] == 1)
		{
			uint8_t t = b[i + 3] & 0x1f;
			if(t >= 1 && t <= 5)
				return false;
			if(i > 256)
				break;
		}
	return n <= sizeof(((App *)0)->header);
}

static bool video_cb(uint8_t *buf, size_t size, int32_t lost, bool recovered, void *user)
{
	(void)lost;
	(void)recovered;
	App *app = user;
	if(only_headers(buf, size))
	{
		memcpy(app->header, buf, size);
		app->header_size = size;
		return true;
	}
	bool ok = packet('V', app->header, app->header_size, buf, size);
	app->header_size = 0;
	return ok;
}

static void audio_settings_cb(uint32_t channels, uint32_t rate, void *user)
{
	App *app = user;
	const char *local = getenv("LOCAL_AUDIO");
	if(!local || strcmp(local, "1"))
		return;
	if(app->audio)
		SDL_CloseAudioDevice(app->audio);
	SDL_AudioSpec want = { 0 };
	want.freq = (int)rate;
	want.format = AUDIO_S16SYS;
	want.channels = (Uint8)channels;
	want.samples = 512;
	app->audio_bytes_per_sec = rate * channels * 2;
	app->audio = SDL_OpenAudioDevice(NULL, 0, &want, NULL, 0);
	if(!app->audio)
		fprintf(stderr, "[E] no sound output: %s\n", SDL_GetError());
	else
		SDL_PauseAudioDevice(app->audio, 0);
}

static void audio_frame_cb(int16_t *buf, size_t samples, void *user)
{
	App *app = user;
	packet('A', (const uint8_t *)buf, samples * 4, NULL, 0);
	if(!app->audio)
		return;
	// Never let sound fall more than ~120 ms behind.
	if(SDL_GetQueuedAudioSize(app->audio) > app->audio_bytes_per_sec / 8)
		SDL_ClearQueuedAudio(app->audio);
	SDL_QueueAudio(app->audio, buf, (Uint32)(samples * (app->audio_bytes_per_sec / 48000)));
}

static void event_cb(ChiakiEvent *ev, void *user)
{
	App *app = user;
	switch(ev->type)
	{
		case CHIAKI_EVENT_CONNECTED:
			event("{\"event\":\"connected\"}");
			break;
		case CHIAKI_EVENT_LOGIN_PIN_REQUEST:
			event("{\"event\":\"passcode\",\"wrong\":%s}", ev->login_pin_request.pin_incorrect ? "true" : "false");
			break;
		case CHIAKI_EVENT_RUMBLE:
			app->rumble = 0x80000000u | (unsigned)ev->rumble.left << 8 | ev->rumble.right;
			break;
		case CHIAKI_EVENT_QUIT:
			event("{\"event\":\"quit\",\"code\":%d,\"error\":%s,\"reason\":\"%s\"}", (int)ev->quit.reason,
				chiaki_quit_reason_is_error(ev->quit.reason) ? "true" : "false",
				chiaki_quit_reason_string(ev->quit.reason));
			done = true;
			break;
		default:
			break;
	}
}

static void *stdin_thread(void *user)
{
	App *app = user;
	char line[64];
	while(fgets(line, sizeof(line), stdin))
	{
		line[strcspn(line, "\r\n")] = 0;
		if(!strncmp(line, "pin ", 4))
			chiaki_session_set_login_pin(&app->session, (const uint8_t *)line + 4, strlen(line + 4));
		else if(!strcmp(line, "idr"))
			chiaki_session_request_idr(&app->session);
		else if(!strcmp(line, "stop"))
			break;
	}
	done = true;
	return NULL;
}

static uint32_t map_button(int b)
{
	switch(b)
	{
		case SDL_CONTROLLER_BUTTON_A: return CHIAKI_CONTROLLER_BUTTON_CROSS;
		case SDL_CONTROLLER_BUTTON_B: return CHIAKI_CONTROLLER_BUTTON_MOON;
		case SDL_CONTROLLER_BUTTON_X: return CHIAKI_CONTROLLER_BUTTON_BOX;
		case SDL_CONTROLLER_BUTTON_Y: return CHIAKI_CONTROLLER_BUTTON_PYRAMID;
		case SDL_CONTROLLER_BUTTON_DPAD_LEFT: return CHIAKI_CONTROLLER_BUTTON_DPAD_LEFT;
		case SDL_CONTROLLER_BUTTON_DPAD_RIGHT: return CHIAKI_CONTROLLER_BUTTON_DPAD_RIGHT;
		case SDL_CONTROLLER_BUTTON_DPAD_UP: return CHIAKI_CONTROLLER_BUTTON_DPAD_UP;
		case SDL_CONTROLLER_BUTTON_DPAD_DOWN: return CHIAKI_CONTROLLER_BUTTON_DPAD_DOWN;
		case SDL_CONTROLLER_BUTTON_LEFTSHOULDER: return CHIAKI_CONTROLLER_BUTTON_L1;
		case SDL_CONTROLLER_BUTTON_RIGHTSHOULDER: return CHIAKI_CONTROLLER_BUTTON_R1;
		case SDL_CONTROLLER_BUTTON_LEFTSTICK: return CHIAKI_CONTROLLER_BUTTON_L3;
		case SDL_CONTROLLER_BUTTON_RIGHTSTICK: return CHIAKI_CONTROLLER_BUTTON_R3;
		case SDL_CONTROLLER_BUTTON_START: return CHIAKI_CONTROLLER_BUTTON_OPTIONS;
		case SDL_CONTROLLER_BUTTON_BACK: return CHIAKI_CONTROLLER_BUTTON_SHARE;
		case SDL_CONTROLLER_BUTTON_GUIDE: return CHIAKI_CONTROLLER_BUTTON_PS;
		case SDL_CONTROLLER_BUTTON_TOUCHPAD: return CHIAKI_CONTROLLER_BUTTON_TOUCHPAD;
		default: return 0;
	}
}

static uint8_t trigger(Sint16 v) { return (uint8_t)(v < 0 ? 0 : v >> 7); }

static void controller_loop(App *app)
{
	ChiakiControllerState st;
	chiaki_controller_state_set_idle(&st);
	SDL_GameController *pad = NULL;
	int8_t touch[CHIAKI_CONTROLLER_TOUCHES_MAX] = { -1, -1 };
	while(!done)
	{
		SDL_Event e;
		bool dirty = false;
		int have = SDL_WaitEventTimeout(&e, 8);
		while(have)
		{
			switch(e.type)
			{
				case SDL_CONTROLLERDEVICEADDED:
					if(!pad)
						pad = SDL_GameControllerOpen(e.cdevice.which);
					break;
				case SDL_CONTROLLERDEVICEREMOVED:
					if(pad && SDL_JoystickInstanceID(SDL_GameControllerGetJoystick(pad)) == e.cdevice.which)
					{
						SDL_GameControllerClose(pad);
						pad = NULL;
						touch[0] = touch[1] = -1;
						chiaki_controller_state_set_idle(&st); // release everything
						dirty = true;
					}
					break;
				case SDL_CONTROLLERBUTTONDOWN:
					st.buttons |= map_button(e.cbutton.button);
					dirty = true;
					break;
				case SDL_CONTROLLERBUTTONUP:
					st.buttons &= ~map_button(e.cbutton.button);
					dirty = true;
					break;
				case SDL_CONTROLLERAXISMOTION:
					switch(e.caxis.axis)
					{
						case SDL_CONTROLLER_AXIS_LEFTX: st.left_x = e.caxis.value; break;
						case SDL_CONTROLLER_AXIS_LEFTY: st.left_y = e.caxis.value; break;
						case SDL_CONTROLLER_AXIS_RIGHTX: st.right_x = e.caxis.value; break;
						case SDL_CONTROLLER_AXIS_RIGHTY: st.right_y = e.caxis.value; break;
						case SDL_CONTROLLER_AXIS_TRIGGERLEFT: st.l2_state = trigger(e.caxis.value); break;
						case SDL_CONTROLLER_AXIS_TRIGGERRIGHT: st.r2_state = trigger(e.caxis.value); break;
					}
					dirty = true;
					break;
				case SDL_CONTROLLERTOUCHPADDOWN:
				case SDL_CONTROLLERTOUCHPADMOTION:
				case SDL_CONTROLLERTOUCHPADUP:
				{
					int f = e.ctouchpad.finger;
					if(f < 0 || f >= CHIAKI_CONTROLLER_TOUCHES_MAX)
						break;
					uint16_t x = (uint16_t)(e.ctouchpad.x * 1919), y = (uint16_t)(e.ctouchpad.y * 1078);
					if(e.type == SDL_CONTROLLERTOUCHPADDOWN && touch[f] < 0)
						touch[f] = chiaki_controller_state_start_touch(&st, x, y);
					else if(e.type == SDL_CONTROLLERTOUCHPADUP && touch[f] >= 0)
					{
						chiaki_controller_state_stop_touch(&st, (uint8_t)touch[f]);
						touch[f] = -1;
					}
					else if(touch[f] >= 0)
						chiaki_controller_state_set_touch_pos(&st, (uint8_t)touch[f], x, y);
					dirty = true;
					break;
				}
			}
			have = SDL_PollEvent(&e);
		}
		if(dirty)
			chiaki_session_set_controller_state(&app->session, &st);
		unsigned r = atomic_exchange(&app->rumble, 0);
		if(pad && (r & 0x80000000u))
			SDL_GameControllerRumble(pad, (Uint16)((r >> 8 & 0xff) * 257), (Uint16)((r & 0xff) * 257), 5000);
	}
	if(pad)
	{
		SDL_GameControllerRumble(pad, 0, 0, 0);
		SDL_GameControllerClose(pad);
	}
}

static int do_stream(ChiakiLog *log)
{
	static App app;
	char host[128], key[17], rp[33], account[32];
	int height;
	ChiakiConnectInfo info = { 0 };
	if(scanf("%127s %16s %32s %31s %d%*c", host, key, rp, account, &height) != 5
		|| strlen(rp) != 32 || !account_from_b64(account, info.psn_account_id))
		return 2;
	info.ps5 = true;
	info.host = host;
	memcpy(info.regist_key, key, strlen(key));
	for(int i = 0; i < 16; i++)
	{
		unsigned v;
		if(sscanf(rp + i * 2, "%2x", &v) != 1)
			return 2;
		info.morning[i] = (uint8_t)v;
	}
	chiaki_connect_video_profile_preset(&info.video_profile,
		height >= 1080 ? CHIAKI_VIDEO_RESOLUTION_PRESET_1080p : CHIAKI_VIDEO_RESOLUTION_PRESET_720p,
		CHIAKI_VIDEO_FPS_PRESET_60);
	info.video_profile.codec = CHIAKI_CODEC_H264;
	info.video_profile_auto_downgrade = true;
	info.packet_loss_max = 0.05;
	info.enable_idr_on_fec_failure = true;

	SDL_SetHint(SDL_HINT_VIDEODRIVER, "dummy");
	SDL_SetHint(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, "1");
	SDL_SetHint(SDL_HINT_JOYSTICK_HIDAPI_PS4_RUMBLE, "1");
	SDL_SetHint(SDL_HINT_JOYSTICK_HIDAPI_PS5_RUMBLE, "1");
	SDL_SetHint(SDL_HINT_NO_SIGNAL_HANDLERS, "1");
	if(SDL_Init(SDL_INIT_VIDEO | SDL_INIT_GAMECONTROLLER) < 0)
	{
		fprintf(stderr, "[E] SDL: %s\n", SDL_GetError());
		return 1;
	}
	if(SDL_InitSubSystem(SDL_INIT_AUDIO) < 0)
		fprintf(stderr, "[E] SDL audio: %s\n", SDL_GetError());

	ChiakiErrorCode err = chiaki_session_init(&app.session, &info, log);
	if(err != CHIAKI_ERR_SUCCESS)
	{
		event("{\"event\":\"quit\",\"code\":-1,\"error\":true,\"reason\":\"%s\"}", chiaki_error_string(err));
		return 1;
	}
	ChiakiOpusDecoder opus;
	chiaki_opus_decoder_init(&opus, log);
	chiaki_opus_decoder_set_cb(&opus, audio_settings_cb, audio_frame_cb, &app);
	ChiakiAudioSink sink;
	chiaki_opus_decoder_get_sink(&opus, &sink);
	chiaki_session_set_audio_sink(&app.session, &sink);
	chiaki_session_set_video_sample_cb(&app.session, video_cb, &app);
	chiaki_session_set_event_cb(&app.session, event_cb, &app);
	if(chiaki_session_start(&app.session) != CHIAKI_ERR_SUCCESS)
		return 1;

	pthread_t t;
	pthread_create(&t, NULL, stdin_thread, &app);
	pthread_detach(t);
	controller_loop(&app);

	chiaki_session_stop(&app.session);
	chiaki_session_join(&app.session);
	if(app.audio)
		SDL_CloseAudioDevice(app.audio);
	// The stdin thread may still use the session, so leave cleanup to process exit.
	_exit(0);
}

int main(int argc, char **argv)
{
	signal(SIGPIPE, SIG_IGN);
	ChiakiLog log;
	chiaki_log_init(&log, CHIAKI_LOG_ERROR | CHIAKI_LOG_WARNING | CHIAKI_LOG_INFO, log_cb, NULL);
	if(argc != 2 || chiaki_lib_init() != CHIAKI_ERR_SUCCESS)
		return 2;
	if(!strcmp(argv[1], "register"))
	{
		// Registration info logs contain keys, so keep only problems.
		chiaki_log_set_level(&log, CHIAKI_LOG_ERROR | CHIAKI_LOG_WARNING);
		return do_register(&log);
	}
	if(!strcmp(argv[1], "stream"))
		return do_stream(&log);
	return 2;
}
