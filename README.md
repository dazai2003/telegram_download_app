# Telegram Media Tools 🚀

A comprehensive suite for downloading and uploading media files from/to Telegram, built in Python using Pyrogram and CustomTkinter. The project provides intuitive GUI applications to migrate, download, and bulk-upload large volumes of Telegram media seamlessly.

## 📦 Features

- **Media Downloader (`App/`)**: A dedicated graphical interface to fetch and download media (videos/images) from target Telegram channels or chats locally.
- **Bulk Uploader (`@Bulk Uploader/`)**: A highly resilient bulk uploader designed for huge batches (10,000+ files). Includes auto-retry, exponential backoff, and robust error handling to bypass `FILE_REFERENCE_EXPIRED` issues.
- **Modern UI**: Both tools are built with `customtkinter`, providing a modern, theme-aware, dark-mode desktop experience.
- **State Management**: Built-in queue tracking (`queue.json` and `*_state.json`) lets you pause, restart, and resume exactly where you left off. 
- **Security First**: All `.session` strings, API keys, and `.env` credentials are appropriately ignored to keep your Telegram account perfectly safe.

## 🛠 Prerequisites

- Python 3.9+
- A Telegram API Key (`API_ID` & `API_HASH`) obtained from [my.telegram.org](https://my.telegram.org/).

## ⚙️ Installation

1. Clone or download this repository locally.
2. Install the required dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Copy the `.env.example` file and rename it to `.env`:
   ```bash
   cp .env.example .env
   ```
4. Open your `.env` file and fill in your `API_ID` and `API_HASH`.

## 🚀 Usage

### To start the Media Downloader:
Run the main script located in the App folder:
```bash
python App/main.py
```

### To start the Bulk Uploader:
Navigate to the Bulk Uploader directory and run its core application. Be sure your `queue.json` targets are ready!

## 🔐 Disclaimer & Security Notes
- **Never upload your `.session` or `.env` files** online, they allow anyone to instantly log into your telegram account. The included `.gitignore` handles this protective measure.
- These scripts interact dynamically with Telegram's servers. Follow rate-limiting constraints to avoid getting temp-banned.

---
*Created by [dazai2003](https://github.com/dazai2003)*
