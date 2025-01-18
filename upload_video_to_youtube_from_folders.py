import os
import sys
import json
import logging
import tkinter
import asyncio
import requests
import pyperclip

from datetime import datetime, timedelta
from win11toast import toast


def load_json(file_path, default_type):
    file_path = os.path.normpath(file_path)

    if os.path.exists(file_path):
        with open(file_path, 'r', encoding='utf-8') as file:
            data = json.load(file)

        return data

    return default_type


config = load_json('config.json', default_type={})
sys.path.append(config['modules_dir'])


from get_channel_credentials import get_channel_credentials
from telegram_notification import send_message_to_thread


def empty_func(args):
    pass


def show_notification(title, message):
    toast(title, message, on_click=lambda args: None, on_dismissed=empty_func)


def save_json(file_path, data):
    file_path = os.path.normpath(file_path)

    with open(file_path, 'w', encoding='utf-8') as file:
        json.dump(data, file, ensure_ascii=False, indent=4)


def initiate_upload(credentials, video_metadata):
    url = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
    headers = {
        "Authorization": f"Bearer {credentials.token}",
        "Content-Type": "application/json"
    }
    response = requests.post(url, headers=headers, data=json.dumps(video_metadata), timeout=10)

    if response.status_code == 200:
        return response.headers["Location"]

    logger.error("Ошибка при инициализации загрузки: %s", response.text)

    raise Exception("Ошибка при инициализации загрузке видео: %s", response.text)


def upload_video(upload_url, video_path):
    headers = {
        "Content-Type": "video/*"
    }

    with open(video_path, 'rb') as video_file:
        response = requests.put(upload_url, headers=headers, data=video_file, timeout=10)

        if response.status_code in [200, 201]:
            return response.json()

        logger.error("Ошибка при загрузке видео: %s", response.text)

        raise Exception("Ошибка при загрузке видео: %s", response.text)


def add_to_current_uploads(video_name, file_path):
    current_uploads = load_json(file_path, default_type=[])
    current_uploads.append({"video_name": video_name, "timestamp": datetime.now().isoformat()})

    save_json(file_path, current_uploads)


def remove_old_uploads(file_path):
    current_uploads = load_json(file_path, default_type=[])
    updated_uploads = [
        upload
        for upload in current_uploads
        if datetime.fromisoformat(upload["timestamp"]) > datetime.now() - timedelta(days=1)
    ]

    if len(current_uploads) > len(updated_uploads):
        save_json(file_path, updated_uploads)

        logger.info("Старые загрузки удалены: %s - %s записи.", len(current_uploads), len(updated_uploads))


def is_video_in_current_uploads(video_name, file_path):
    current_uploads = load_json(file_path, default_type=[])

    return any(upload["video_name"] == video_name for upload in current_uploads)


def remove_current_upload(video_name, file_path):
    current_uploads = load_json(file_path, default_type=[])
    updated_uploads = [upload for upload in current_uploads if upload["video_name"] != video_name]

    save_json(file_path, updated_uploads)


def main():
    uploaded_videos = load_json(config["uploaded_videos_json"], default_type=[])
    remove_old_uploads(config["current_uploads_json"])

    root = tkinter.Tk()
    root.withdraw()

    notification_counter = [0]

    for profile in config["profiles"]:
        video_folder_paths = profile["video_folder_paths"]

        for video_folder_path in video_folder_paths:
            if not os.path.exists(video_folder_path):
                logger.warning("Путь не существует: %s", video_folder_path)
                continue

            for filename in os.listdir(video_folder_path):
                if not filename.lower().endswith(('.mp4', '.mkv', '.webm')) or filename in uploaded_videos:
                    continue

                if is_video_in_current_uploads(filename, config["current_uploads_json"]):
                    continue

                video_path = os.path.join(video_folder_path, filename)
                logger.info("Начата загрузка видео: %s", video_path)

                client_secret_path = profile["client_secret_path"]
                token_path = profile["token_path"]
                channel_name = profile["channel_name"]
                credentials = get_channel_credentials(
                    logger,
                    client_secret_path,
                    token_path,
                    channel_name
                )

                add_to_current_uploads(filename, config["current_uploads_json"])

                try:
                    video_metadata = {
                        "snippet": {
                            "title": filename[:100],
                            "description": '',
                            "tags": [''],
                            "categoryId": "22",
                            "privacyStatus": "unlisted",
                            "selfDeclaredMadeForKids": False
                        },
                        "status": {
                            "privacyStatus": "unlisted"
                        }
                    }

                    upload_url = initiate_upload(credentials, video_metadata)
                    response = upload_video(upload_url, video_path)
                    uploaded_videos.append(filename)

                    remove_current_upload(filename, config["current_uploads_json"])

                    video_id = response["id"]
                    video_url = f'https://www.youtube.com/watch?v={video_id}'
                    logger.info("Видео '%s' загружено на YouTube: %s", filename, video_url)

                    pyperclip.copy(video_url)

                    show_notification(
                        title="Видео из папки загружено на YouTube",
                        message=f"Видео '{filename}' загружено на YouTube"
                    )

                    asyncio.run(send_message_to_thread(logger, video_url, topic_name='important'))

                    save_json(config["uploaded_videos_json"], uploaded_videos)
                except Exception as err:
                    logger.error("Ошибка при загрузке видео '%s' на канал %s: %s", filename, channel_name, err)

                return

    if not notification_counter[0]:
        root.destroy()
    else:
        root.mainloop()


def set_logger(log_folder=None):
    logger = logging.getLogger()
    logger.setLevel(logging.INFO)
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s', datefmt='%Y-%m-%d %H:%M:%S')

    if log_folder:  # Создание файла с логами только если указана папка
        log_filename = datetime.now().strftime('%Y-%m-%d %H-%M-%S.log')
        log_file_path = os.path.join(log_folder, log_filename)

        os.makedirs(log_folder, exist_ok=True)

        file_handler = logging.FileHandler(log_file_path, encoding='utf-8')
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    return logger


if __name__ == "__main__":
    logger = set_logger(log_folder=config["log_folder"])

    main()
