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
BASE_DIR = Path(__file__).resolve().parent
VIDEOS_DIR = BASE_DIR / "videos"
POSTED_FILE = BASE_DIR / "posted.json"
CAPTIONS_FILE = BASE_DIR / "captions.json"
HISTORY_FILE = BASE_DIR / "topics_history.json"
GENERATED_DIR = BASE_DIR / "generated"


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


def publish_reel(video_path: Path, caption: str, cover_path: Path | None = None) -> tuple[str, str | None]:
    print(f"Uploading {video_path.name} to catbox.moe...")
    video_url = upload_to_catbox(video_path)
    print(f"Video URL: {video_url}")

    payload = {
        "media_type": "REELS",
        "video_url": video_url,
        "caption": caption,
        "share_to_feed": "true",
        "access_token": IG_ACCESS_TOKEN,
    }

    if cover_path and cover_path.exists():
        print(f"Uploading cover {cover_path.name} to catbox.moe...")
        cover_url = upload_to_catbox(cover_path)
        print(f"Cover URL: {cover_url}")
        payload["cover_url"] = cover_url
    else:
        payload["thumb_offset"] = "2000"

    print("Creating Instagram Reel container...")
    container = graph_post(f"{IG_USER_ID}/media", payload)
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
    permalink = None
    try:
        info = graph_get(media_id, {"fields": "id,permalink", "access_token": IG_ACCESS_TOKEN})
        permalink = info.get("permalink")
    except Exception as exc:
        print(f"Could not fetch permalink: {exc}")
    print(f"Published! Media ID: {media_id} | Permalink: {permalink}")
    return media_id, permalink


def main():
    posted = json.loads(POSTED_FILE.read_text(encoding="utf-8")) if POSTED_FILE.exists() else []
    captions = json.loads(CAPTIONS_FILE.read_text(encoding="utf-8")) if CAPTIONS_FILE.exists() else {}
    history = json.loads(HISTORY_FILE.read_text(encoding="utf-8")) if HISTORY_FILE.exists() else []

    all_videos = sorted(p for p in VIDEOS_DIR.glob("*.mp4")) if VIDEOS_DIR.exists() else []
    remaining = [p for p in all_videos if p.name not in posted]

    if remaining:
        video = remaining[0]
        caption = captions.get(
            video.name,
            "Maths shortcut trick! ⚡ Save for exams 📌\n\n#mathstricks #maths #quant #ssc #viralreels",
        )
        media_id, permalink = publish_reel(video, caption, cover_path=None)
        posted.append(video.name)
        POSTED_FILE.write_text(json.dumps(posted, indent=2) + "\n", encoding="utf-8")
        print(f"Updated {POSTED_FILE.name} with {video.name}")
        return 0

    # All pre-made videos posted -> Auto-generate brand-new unique studio Reel via Gemini!
    print("All pre-made videos posted! Generating a brand-new unique Reel via Gemini...")
    if not os.environ.get("GEMINI_API_KEY"):
        raise RuntimeError("GEMINI_API_KEY is required to auto-generate new Reels.")

    subprocess.run([sys.executable, str(BASE_DIR / "generate_reel.py")], check=True)
    meta_files = sorted(GENERATED_DIR.glob("*.json"))
    if not meta_files:
        raise RuntimeError("generate_reel.py did not produce metadata JSON.")

    meta = json.loads(meta_files[-1].read_text(encoding="utf-8"))
    video_path = Path(meta["video"])
    cover_path = Path(meta["cover"])
    caption = meta["caption"]

    media_id, permalink = publish_reel(video_path, caption, cover_path=cover_path)

    history.append({
        "topic": meta["topic"],
        "category": meta["category"],
        "answer": meta.get("answer"),
        "source": "gemini_auto",
        "media_id": media_id,
        "permalink": permalink,
        "date": time.strftime("%Y-%m-%d"),
    })
    HISTORY_FILE.write_text(json.dumps(history, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Updated {HISTORY_FILE.name} with new unique topic: {meta['topic']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
