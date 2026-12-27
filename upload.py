import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

IG_USER_ID = os.environ.get("IG_USER_ID", "41249486131331193")
IG_ACCESS_TOKEN = os.environ["IG_ACCESS_TOKEN"]
VIDEOS_DIR = Path("videos")
POSTED_FILE = Path("posted.json")
CAPTIONS_FILE = Path("captions.json")


def upload_to_catbox(file_path: Path) -> str:
    result = subprocess.run(
        [
            "curl",
            "-sS",
            "-F",
            "reqtype=fileupload",
            "-F",
            f"fileToUpload=@{file_path}",
            "https://catbox.moe/user/api.php",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    url = result.stdout.strip()
    if not url.startswith("https://"):
        raise RuntimeError(f"Unexpected catbox response: {url}")
    return url


def graph_post(endpoint: str, data: dict) -> dict:
    url = f"https://graph.instagram.com/v21.0/{endpoint}"
    encoded = urllib.parse.urlencode(data).encode("utf-8")
    req = urllib.request.Request(url, data=encoded, method="POST")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def graph_get(endpoint: str, params: dict) -> dict:
    qs = urllib.parse.urlencode(params)
    url = f"https://graph.instagram.com/v21.0/{endpoint}?{qs}"
    with urllib.request.urlopen(url, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main():
    posted = json.loads(POSTED_FILE.read_text(encoding="utf-8")) if POSTED_FILE.exists() else []
    captions = json.loads(CAPTIONS_FILE.read_text(encoding="utf-8")) if CAPTIONS_FILE.exists() else {}

    all_videos = sorted(p for p in VIDEOS_DIR.glob("*.mp4"))
    remaining = [p for p in all_videos if p.name not in posted]

    if not remaining:
        print("All videos have already been posted!")
        return

    video = remaining[0]
    caption = captions.get(
        video.name,
        "Maths shortcut trick! ⚡ Save for exams 📌\n\n#mathstricks #maths #quant #ssc #viralreels",
    )

    print(f"Uploading {video.name} to catbox.moe...")
    video_url = upload_to_catbox(video)
    print(f"Public URL: {video_url}")

    print("Creating Instagram Reel container...")
    container = graph_post(
        f"{IG_USER_ID}/media",
        {
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "share_to_feed": "true",
            "thumb_offset": "2000",
            "access_token": IG_ACCESS_TOKEN,
        },
    )
    container_id = container["id"]
    print(f"Container ID: {container_id}")

    for attempt in range(1, 31):
        status = graph_get(
            container_id,
            {"fields": "status_code,status", "access_token": IG_ACCESS_TOKEN},
        )
        code = status.get("status_code")
        print(f"Attempt {attempt}: {code}")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Container failed: {status}")
        time.sleep(10)
    else:
        raise TimeoutError("Timed out waiting for Reel container to process.")

    print("Publishing Reel...")
    pub = graph_post(
        f"{IG_USER_ID}/media_publish",
        {"creation_id": container_id, "access_token": IG_ACCESS_TOKEN},
    )
    media_id = pub["id"]
    print(f"Published! Media ID: {media_id}")

    try:
        info = graph_get(
            media_id,
            {"fields": "id,permalink", "access_token": IG_ACCESS_TOKEN},
        )
        print(f"Permalink: {info.get('permalink')}")
    except Exception as exc:
        print(f"Could not fetch permalink: {exc}")

    posted.append(video.name)
    POSTED_FILE.write_text(json.dumps(posted, indent=2) + "\n", encoding="utf-8")
    print(f"Updated {POSTED_FILE} with {video.name}")


if __name__ == "__main__":
    sys.exit(main())
