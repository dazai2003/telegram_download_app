"""
main.py — Entry point for the Telegram Media Downloader.
"""

import sys
import os

# Ensure App/ is on the path when running from project root
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ui import App


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
