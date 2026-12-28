"""Lets newer copies of the program files in this folder replace the installed ones."""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NAMES = {"viewer", "web", "remote", "video", "ps5", "textproc", "usbmode"}


class Finder:
    @staticmethod
    def find_spec(name, path=None, target=None):
        if name not in NAMES:
            return None
        file = os.path.join(HERE, name + ".py")
        try:
            with open(file, "rb") as f:
                compile(f.read(), file, "exec")
        except (OSError, SyntaxError, ValueError):
            return None  # missing or damaged: use the installed file
        return importlib.util.spec_from_file_location(name, file)


sys.meta_path.insert(0, Finder)
