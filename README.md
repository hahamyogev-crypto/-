# gta-he: כתוביות בעברית מעל HDMI, ל-Raspberry Pi 5

**מצב: טיוטה ראשונה.** קריאת הטקסט נבדקה על תמונות מלאכותיות בלבד. הווידאו, התרגום ובניית התמונה עוד לא נבדקו.

## בניית קובץ ה-SD בענן
1. פותחים ב-GitHub מאגר ציבורי חדש ומעלים את כל הקבצים, כולל התיקייה `.github` (לפעמים היא מוסתרת במחשב).
2. בלשונית Actions מחכים לסיום Build SD image.
3. מורידים את `gta-he.img.xz` מתוך Releases.
4. צורבים עם Raspberry Pi Imager לכרטיס של 16GB ומעלה (Use custom).

## בלי GitHub
על Pi 5 עם Raspberry Pi OS Lite 64-bit: `sudo bash install.sh` ואז `sudo reboot`.

## חיבור
PS5 -> כניסת HDMI (X1300 / C790 / כרטיס USB) -> Pi 5 -> יציאת HDMI0 (הקרובה ל-USB-C) -> טלוויזיה.
- ב-PS5: לכבות HDCP, לבחור 1080p, לכבות HDR ו-120Hz, ולהפעיל כתוביות באנגלית.
- שמע כבוי כברירת מחדל. ראו AUDIO_IN ו-AUDIO_OUT בקובץ ההגדרות.

## הגדרות ותקלות
בכונן `bootfs` של הכרטיס: `gta-he.conf` להגדרות, `gta-he.log` ללוג.
לבדיקת השהיה בלי תרגום: `PASSTHROUGH=1`.
