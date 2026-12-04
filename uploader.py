"""
YouTube Studio Bulk Uploader & Scheduler
======================================
Reads numbered videos from ./Videos (1.*, 2.*, 3.*, ...) and metadata/schedule
entries from ./title.txt in the exact format:

    title:Date:month:year:Hours:Minutes

Launches Brave/Chrome/Edge with a persistent ./browser_profile directory and
remote debugging enabled so the user logs into YouTube Studio once, keeps it open,
and chooses either:
  [1] Schedule each video for its Date:month:year:Hours:Minutes in title.txt
  [2] Upload immediately as Public / Unlisted / Private
"""

from __future__ import annotations

import datetime
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from playwright.sync_api import Page, sync_playwright

BASE_DIR = Path(__file__).resolve().parent
VIDEOS_DIR = BASE_DIR / "Videos"
TITLE_FILE = BASE_DIR / "title.txt"
PROFILE_DIR = BASE_DIR / "browser_profile"
PROGRESS_FILE = BASE_DIR / "upload_progress.json"

VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")

BROWSER_CANDIDATES = {
    "1": (
        "Brave",
        [
            r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
            r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
        ],
    ),
    "2": (
        "Chrome",
        [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        ],
    ),
    "3": (
        "Edge",
        [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ],
    ),
}

CLOSE_DIALOG_SELECTORS = (
    "ytcp-video-share-dialog ytcp-button:has-text('Close')",
    "ytcp-video-share-dialog button:has-text('Close')",
    "ytcp-video-share-dialog [aria-label='Close']",
    "ytcp-video-share-dialog #close-button",
    "ytcp-uploads-still-processing-dialog #close-button",
    "ytcp-uploads-still-processing-dialog ytcp-button:has-text('Close')",
    "tp-yt-paper-dialog[opened] ytcp-button:has-text('Close')",
    "tp-yt-paper-dialog[opened] [aria-label='Close']",
    "tp-yt-paper-dialog[opened] #close-button",
)


@dataclass
class VideoJob:
    index: int
    file_path: Path
    title: str
    publish_dt: datetime.datetime


def parse_month(token: str) -> int:
    t = token.strip()
    if t.isdigit():
        m = int(t)
        if 1 <= m <= 12:
            return m
    for fmt in ("%b", "%B"):
        try:
            return datetime.datetime.strptime(t, fmt).month
        except ValueError:
            pass
    raise ValueError(f"Invalid month value: {token!r}")


def find_numbered_video(index: int) -> Optional[Path]:
    for ext in VIDEO_EXTS:
        candidate = VIDEOS_DIR / f"{index}{ext}"
        if candidate.is_file():
            return candidate
    for p in sorted(VIDEOS_DIR.iterdir()) if VIDEOS_DIR.exists() else []:
        if p.is_file() and p.stem == str(index) and p.suffix.lower() in VIDEO_EXTS:
            return p
    return None


def load_jobs() -> list[VideoJob]:
    if not VIDEOS_DIR.exists():
        raise FileNotFoundError(f"Missing folder: {VIDEOS_DIR}")
    if not TITLE_FILE.exists():
        raise FileNotFoundError(f"Missing file: {TITLE_FILE}")

    raw_lines = [
        ln.strip()
        for ln in TITLE_FILE.read_text(encoding="utf-8-sig").splitlines()
        if ln.strip() and not ln.lstrip().startswith("#")
    ]
    if not raw_lines:
        raise ValueError(f"No active video entries found in {TITLE_FILE}")

    jobs: list[VideoJob] = []
    missing_videos: list[str] = []

    for idx, line in enumerate(raw_lines, start=1):
        parts = line.rsplit(":", 5)
        if len(parts) != 6:
            raise ValueError(
                f"Line {idx} invalid format (expected title:Date:month:year:Hours:Minutes): {line!r}"
            )
        title, day_s, month_s, year_s, hour_s, min_s = (p.strip() for p in parts)
        if not title:
            raise ValueError(f"Line {idx} has an empty title: {line!r}")

        month = parse_month(month_s)
        dt = datetime.datetime(int(year_s), month, int(day_s), int(hour_s), int(min_s))

        vid_path = find_numbered_video(idx)
        if vid_path is None:
            missing_videos.append(f"Videos\\{idx}.mp4 (for line {idx}: {title[:45]})")
        else:
            jobs.append(VideoJob(index=idx, file_path=vid_path, title=title, publish_dt=dt))

    if missing_videos:
        joined = "\n  - ".join(missing_videos)
        raise FileNotFoundError(
            "Videos must be named 1, 2, 3, ... inside the Videos subfolder.\n"
            f"Missing files:\n  - {joined}"
        )
    return jobs


def pick_free_port(preferred: int = 9222) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def find_browser_exe(choice: str) -> tuple[str, str]:
    name, paths = BROWSER_CANDIDATES[choice]
    for path in paths:
        if Path(path).is_file():
            return name, path
    for _, (alt_name, alt_paths) in BROWSER_CANDIDATES.items():
        for path in alt_paths:
            if Path(path).is_file():
                return alt_name, path
    raise FileNotFoundError("Could not find Brave, Chrome, or Edge installed on this machine.")


def launch_browser_for_login(browser_choice: str) -> int:
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    port = pick_free_port(9222)
    name, exe_path = find_browser_exe(browser_choice)
    print(f"\nLaunching {name} with persistent profile:\n  {PROFILE_DIR}")
    subprocess.Popen(
        [
            exe_path,
            f"--remote-debugging-port={port}",
            f"--user-data-dir={PROFILE_DIR}",
            "--no-first-run",
            "--no-default-browser-check",
            "https://studio.youtube.com",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    deadline = time.time() + 25
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1) as resp:
                if resp.status == 200:
                    return port
        except Exception:
            time.sleep(0.5)
    raise RuntimeError(f"{name} debug port {port} did not respond in time.")


def load_progress() -> dict[str, str]:
    if PROGRESS_FILE.exists():
        try:
            return json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_progress(progress: dict[str, str]) -> None:
    PROGRESS_FILE.write_text(json.dumps(progress, indent=2), encoding="utf-8")


def dismiss_backdrops(page: Page) -> None:
    for attempt in range(18):
        clicked = False
        for sel in CLOSE_DIALOG_SELECTORS:
            cb = page.locator(sel).first
            try:
                if cb.count() > 0 and cb.is_visible():
                    cb.click(timeout=2000)
                    clicked = True
                    page.wait_for_timeout(400)
            except Exception:
                pass
        bd = page.locator("tp-yt-iron-overlay-backdrop.opened").first
        if bd.count() == 0 or not bd.is_visible():
            return
        if not clicked and attempt >= 3:
            try:
                page.keyboard.press("Escape")
            except Exception:
                pass
        page.wait_for_timeout(450)


def inject_file_via_cdp(cdp, file_path: Path) -> None:
    js_find = """
    (function findFileInput(root) {
        const direct = root.querySelector("input[type='file'][name='Filedata'], input[type='file']");
        if (direct) return direct;
        for (const el of root.querySelectorAll('*')) {
            if (el.shadowRoot) {
                const hit = findFileInput(el.shadowRoot);
                if (hit) return hit;
            }
        }
        return null;
    })(document)
    """
    obj_id = None
    last_res = None
    for _ in range(20):
        last_res = cdp.send("Runtime.evaluate", {"expression": js_find, "returnByValue": False})
        obj_id = last_res.get("result", {}).get("objectId")
        if obj_id:
            break
        time.sleep(0.5)
    if not obj_id:
        raise RuntimeError(f"Could not find upload <input type='file'>: {last_res}")

    cdp.send("DOM.getDocument", {"depth": 1})
    cdp.send("DOM.setFileInputFiles", {"files": [str(file_path)], "objectId": obj_id})


def wait_for_details_or_limit(page: Page, job: VideoJob, timeout_sec: int = 45) -> bool:
    deadline = time.time() + timeout_sec
    title_box = page.locator("ytcp-uploads-dialog #textbox").first
    while time.time() < deadline:
        if title_box.count() > 0 and title_box.is_visible():
            return True
        dlg = page.locator("ytcp-uploads-dialog").first
        if dlg.count() > 0 and dlg.is_visible():
            txt = dlg.inner_text().lower()
            if "daily upload limit" in txt or "upload limit reached" in txt:
                print(f"\n[STOPPED] YouTube Studio daily upload limit reached at #{job.index} ({job.title}).")
                return False
        page.wait_for_timeout(500)
    raise RuntimeError(f"Timed out waiting for Details step on video #{job.index}")


def format_date_like_sample(dt: datetime.datetime, sample_text: str) -> str:
    s = sample_text.strip()
    if re.match(r"^[A-Za-z]+\s+\d{1,2},\s+\d{4}$", s):
        return f"{dt.strftime('%b')} {dt.day}, {dt.year}"
    if re.match(r"^\d{1,2}\s+[A-Za-z]+\s+\d{4}$", s):
        return f"{dt.day} {dt.strftime('%b')} {dt.year}"
    if re.match(r"^\d{1,2}/\d{1,2}/\d{4}$", s):
        return f"{dt.day:02d}/{dt.month:02d}/{dt.year}"
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return dt.date().isoformat()
    return f"{dt.day} {dt.strftime('%b')} {dt.year}"


def parse_displayed_date(text: str) -> Optional[datetime.date]:
    s = text.strip()
    for fmt in ("%b %d, %Y", "%d %b %Y", "%B %d, %Y", "%d %B %Y", "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def fill_details_step(page: Page, job: VideoJob, made_for_kids: bool) -> None:
    title_box = page.locator(
        "ytcp-uploads-dialog #textbox[aria-label*='title' i], ytcp-uploads-dialog #textbox"
    ).first
    title_box.wait_for(state="visible", timeout=20000)
    page.wait_for_timeout(1000)

    title_box.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    title_box.fill(job.title[:100])
    page.wait_for_timeout(400)

    radio_name = "VIDEO_MADE_FOR_KIDS_MFK" if made_for_kids else "VIDEO_MADE_FOR_KIDS_NOT_MFK"
    kids_radio = page.locator(f"tp-yt-paper-radio-button[name='{radio_name}']").first
    if kids_radio.count() > 0:
        kids_radio.scroll_into_view_if_needed()
        if kids_radio.get_attribute("checked") is None:
            kids_radio.click()
            page.wait_for_timeout(350)


def step_to_visibility(page: Page) -> None:
    for _ in range(8):
        vis = page.locator("ytcp-video-visibility-select").first
        if vis.count() > 0 and vis.is_visible():
            return
        nxt = page.locator("#next-button").first
        if nxt.count() > 0 and nxt.is_visible():
            nxt.click()
            page.wait_for_timeout(800)
        else:
            page.wait_for_timeout(450)


def apply_visibility_and_save(page: Page, job: VideoJob, mode: str, immediate_vis: str) -> bool:
    step_to_visibility(page)

    if mode == "schedule":
        dp = page.locator("#datepicker-trigger").first
        if not (dp.count() > 0 and dp.is_visible()):
            for cand in (
                page.locator("ytcp-video-visibility-select #second-container").first,
                page.locator("#second-container-expand-button").first,
                page.locator("tp-yt-paper-radio-button[name='SCHEDULE'], #schedule-radio-button").first,
                page.locator("ytcp-uploads-dialog").get_by_text("Schedule", exact=True).first,
            ):
                try:
                    if cand.count() > 0 and cand.is_visible():
                        cand.scroll_into_view_if_needed()
                        cand.click()
                        page.wait_for_timeout(600)
                        if dp.count() > 0 and dp.is_visible():
                            break
                except Exception:
                    pass

        dp.wait_for(state="visible", timeout=12000)
        formatted_date = format_date_like_sample(job.publish_dt, dp.inner_text())
        dp.click()
        page.wait_for_timeout(400)

        date_inp = page.locator("ytcp-date-picker input, tp-yt-paper-dialog input").last
        date_inp.wait_for(state="visible", timeout=8000)
        date_inp.click()
        page.keyboard.press("Control+A")
        date_inp.fill(formatted_date)
        page.keyboard.press("Enter")
        page.wait_for_timeout(500)

        if parse_displayed_date(dp.inner_text()) != job.publish_dt.date():
            raise RuntimeError(
                f"Date mismatch for video #{job.index}: expected {job.publish_dt.date()}, got {dp.inner_text()!r}"
            )

        time_inp = page.locator(
            "#time-of-day-container input, ytcp-form-input-container#time-of-day-container input"
        ).first
        if time_inp.count() == 0:
            time_inp = page.locator("ytcp-video-visibility-select input").last
        sample_time = time_inp.input_value().strip()
        if "AM" in sample_time.upper() or "PM" in sample_time.upper():
            target_time = job.publish_dt.strftime("%I:%M %p").lstrip("0")
        else:
            target_time = job.publish_dt.strftime("%H:%M")

        time_inp.click()
        page.wait_for_timeout(250)
        page.keyboard.press("Control+A")
        time_inp.fill(target_time)
        page.keyboard.press("Enter")
        page.wait_for_timeout(350)
        page.locator("ytcp-uploads-dialog h1").first.click()
        page.wait_for_timeout(900)

        if time_inp.input_value().strip().upper() != target_time.upper():
            time_inp.click()
            page.wait_for_timeout(350)
            opt = page.locator(f"tp-yt-paper-item:has-text('{target_time}')").first
            if opt.count() > 0 and opt.is_visible():
                opt.click()
                page.wait_for_timeout(500)
    else:
        vis_map = {"public": "PUBLIC", "unlisted": "UNLISTED", "private": "PRIVATE"}
        radio = page.locator(f"tp-yt-paper-radio-button[name='{vis_map[immediate_vis]}']").first
        radio.wait_for(state="visible", timeout=10000)
        radio.scroll_into_view_if_needed()
        radio.click()
        page.wait_for_timeout(500)

    # Wait for upload bytes transfer to finish
    transfer_deadline = time.time() + 300
    while time.time() < transfer_deadline:
        prog = page.locator("ytcp-video-upload-progress .progress-label, span.progress-label").first
        ptxt = prog.inner_text() if prog.count() > 0 else ""
        if "Uploading" not in ptxt or "100%" in ptxt:
            break
        page.wait_for_timeout(1500)

    # Wait for YouTube Studio "Saving…" indicator to become "Saved as private"
    hdr = page.locator("ytcp-uploads-dialog .header").first
    for _ in range(70):
        if hdr.count() > 0 and "saving" not in hdr.inner_text().lower():
            break
        page.wait_for_timeout(500)
    page.wait_for_timeout(400)

    done_btn = page.locator("#done-button").first
    done_btn.wait_for(state="visible", timeout=15000)
    if done_btn.get_attribute("aria-disabled") == "true":
        raise RuntimeError(f"Save/Schedule button disabled for video #{job.index} ({job.title}).")

    done_btn.click()
    page.wait_for_timeout(2000)

    conf_deadline = time.time() + 35
    retried = False
    while time.time() < conf_deadline:
        for csel in ("ytcp-video-share-dialog", "ytcp-uploads-still-processing-dialog"):
            dlg = page.locator(csel).first
            if dlg.count() > 0 and dlg.is_visible():
                txt = dlg.inner_text().lower()
                if "limit" in txt:
                    print(f"\n[STOPPED] Upload limit reported at video #{job.index}.")
                    return False
                dismiss_backdrops(page)
                return True

        up_dlg = page.locator("ytcp-uploads-dialog").first
        if up_dlg.count() > 0 and up_dlg.is_visible():
            utxt = up_dlg.inner_text().lower()
            if "daily upload limit" in utxt or "upload limit reached" in utxt:
                print(f"\n[STOPPED] Daily upload limit reached at video #{job.index}.")
                return False
            if not retried and time.time() > conf_deadline - 27:
                if done_btn.count() > 0 and done_btn.is_visible() and done_btn.get_attribute("aria-disabled") != "true":
                    done_btn.click()
                    retried = True
                    page.wait_for_timeout(1500)
        else:
            page.wait_for_timeout(900)
            dismiss_backdrops(page)
            return True
        page.wait_for_timeout(500)

    return True


def finish_any_drafts(ctx, studio_base: str, jobs: list[VideoJob], mode: str, immediate_vis: str, made_for_kids: bool) -> None:
    """Second-pass check: converts any Draft created while YouTube Checks ran into Scheduled/Published."""
    tab_suffixes = ("/videos/short", "/videos/upload")
    for suffix in tab_suffixes:
        page = ctx.new_page()
        page.bring_to_front()
        page.goto(studio_base + suffix, wait_until="domcontentloaded")
        try:
            page.locator("ytcp-video-row").first.wait_for(state="visible", timeout=15000)
        except Exception:
            page.close()
            continue
        page.wait_for_timeout(1200)

        for job in jobs:
            prev_btn = page.locator("#navigate-before").first
            while prev_btn.count() > 0 and prev_btn.get_attribute("aria-disabled") != "true":
                prev_btn.click()
                page.wait_for_timeout(1000)

            for _ in (1, 2):
                rows = page.locator("ytcp-video-row").filter(has_text=job.title[:80])
                if rows.count() > 0:
                    for i in range(rows.count()):
                        rtxt = rows.nth(i).inner_text()
                        if "Draft" in rtxt:
                            edit_btn = rows.nth(i).locator(
                                "button:has-text('Edit draft'), ytcp-button:has-text('Edit draft')"
                            ).first
                            if edit_btn.count() > 0 and edit_btn.is_visible() and edit_btn.get_attribute("aria-disabled") != "true":
                                print(f"  -> Finalizing Draft for #{job.index}: {job.title}")
                                edit_btn.click()
                                page.locator("ytcp-uploads-dialog #textbox").first.wait_for(
                                    state="visible", timeout=15000
                                )
                                fill_details_step(page, job, made_for_kids)
                                ok = apply_visibility_and_save(page, job, mode, immediate_vis)
                                if not ok:
                                    page.close()
                                    return
                                dismiss_backdrops(page)
                            break
                    break
                nxt = page.locator("#navigate-after").first
                if nxt.count() > 0 and nxt.get_attribute("aria-disabled") != "true":
                    nxt.click()
                    page.wait_for_timeout(1200)
                else:
                    break
        page.close()


def _safe_accept_dialog(dialog) -> None:
    try:
        dialog.accept()
    except Exception:
        pass


def extract_studio_base(ctx) -> tuple[str, Page]:
    for pg in ctx.pages:
        if "studio.youtube.com" in pg.url:
            m = re.search(r"(https://studio\.youtube\.com/channel/[^/?#]+)", pg.url)
            if m:
                return m.group(1), pg
            pg.goto("https://studio.youtube.com", wait_until="domcontentloaded")
            pg.wait_for_timeout(2000)
            m = re.search(r"(https://studio\.youtube\.com/channel/[^/?#]+)", pg.url)
            if m:
                return m.group(1), pg
    pg = ctx.pages[0] if ctx.pages else ctx.new_page()
    pg.goto("https://studio.youtube.com", wait_until="domcontentloaded")
    pg.wait_for_timeout(2500)
    m = re.search(r"(https://studio\.youtube\.com/channel/[^/?#]+)", pg.url)
    if m:
        return m.group(1), pg
    raise RuntimeError("Could not detect YouTube Studio channel URL. Make sure you are signed into Studio first.")


def main() -> None:
    print("=== YouTube Studio Bulk Uploader & Scheduler ===")
    try:
        jobs = load_jobs()
    except Exception as exc:
        print(f"\n[Error loading Videos/title.txt] {exc}")
        sys.exit(1)

    print(f"\nLoaded {len(jobs)} video(s) from {TITLE_FILE.name} & {VIDEOS_DIR.name}\\:")
    for j in jobs:
        print(f"  {j.index:02d}. {j.file_path.name} -> {j.title} | {j.publish_dt.strftime('%d %b %Y %H:%M')}")

    print("\nChoose action:")
    print("  1) Schedule all videos using Date:month:year:Hours:Minutes from title.txt")
    print("  2) Upload / Publish immediately (Public, Unlisted, or Private)")
    action_choice = input("Enter 1 or 2 [default: 1]: ").strip() or "1"
    mode = "schedule" if action_choice == "1" else "upload"

    immediate_vis = "public"
    if mode == "upload":
        vis_choice = input("Visibility (1=Public, 2=Unlisted, 3=Private) [default: 1]: ").strip() or "1"
        immediate_vis = {"1": "public", "2": "unlisted", "3": "private"}.get(vis_choice, "public")

    kids_choice = input("Made for Kids? (y/n) [default: n]: ").strip().lower() or "n"
    made_for_kids = kids_choice == "y"

    print("\nChoose browser:")
    print("  1) Brave (default)")
    print("  2) Google Chrome")
    print("  3) Microsoft Edge")
    browser_choice = input("Enter 1, 2, or 3 [default: 1]: ").strip() or "1"
    if browser_choice not in BROWSER_CANDIDATES:
        browser_choice = "1"

    port = launch_browser_for_login(browser_choice)
    print(
        "\n>>> Browser is open at YouTube Studio.\n"
        ">>> Log into your channel (only needed the first time) and keep YouTube Studio open.\n"
        ">>> When ready, press ENTER here to start uploading..."
    )
    input()

    progress = load_progress()
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=30000)
        try:
            ctx = browser.contexts[0]
            studio_base, seed_page = extract_studio_base(ctx)
            print(f"\nConnected to channel: {studio_base}")

            active_page = seed_page
            for job in jobs:
                key = f"{job.index}:{job.title}"
                if progress.get(key) == "done":
                    print(f"[{job.index:02d}/{len(jobs):02d}] Already completed earlier, skipping: {job.title}")
                    continue

                print(f"\n[{job.index:02d}/{len(jobs):02d}] Uploading {job.file_path.name}: {job.title}")
                fresh = ctx.new_page()
                fresh.on("dialog", _safe_accept_dialog)
                fresh.goto(studio_base + "/videos/upload", wait_until="domcontentloaded")
                fresh.locator("#create-icon, ytcp-button#create-icon, button[aria-label='Create']").first.wait_for(
                    state="visible", timeout=25000
                )
                fresh.bring_to_front()
                if len(ctx.pages) > 1 and active_page != fresh:
                    try:
                        active_page.close()
                    except Exception:
                        pass
                active_page = fresh
                cdp = ctx.new_cdp_session(active_page)
                active_page.wait_for_timeout(500)

                create_btn = active_page.locator(
                    "#create-icon, ytcp-button#create-icon, button[aria-label='Create']"
                ).first
                create_btn.click()
                active_page.wait_for_timeout(600)

                upload_item = active_page.locator(
                    "tp-yt-paper-item#text-item-0, tp-yt-paper-item:has-text('Upload videos')"
                ).first
                upload_item.wait_for(state="visible", timeout=10000)
                upload_item.click()

                active_page.locator("#select-files-button").first.wait_for(state="visible", timeout=15000)
                active_page.wait_for_timeout(300)
                inject_file_via_cdp(cdp, job.file_path)

                if not wait_for_details_or_limit(active_page, job):
                    break

                fill_details_step(active_page, job, made_for_kids)
                ok = apply_visibility_and_save(active_page, job, mode, immediate_vis)
                if not ok:
                    break

                progress[key] = "done"
                save_progress(progress)
                tag = job.publish_dt.strftime("%d %b %Y %H:%M") if mode == "schedule" else immediate_vis.upper()
                print(f"[{job.index:02d}/{len(jobs):02d}] Done -> {tag}")

            print("\nRunning Draft check pass in Studio to ensure nothing remained as Draft...")
            finish_any_drafts(ctx, studio_base, jobs, mode, immediate_vis, made_for_kids)
            print("\nAll done! Check YouTube Studio Content tab to review your videos.")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
