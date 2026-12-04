# YouTube-Auto-Uploader-Scheduler
Automated YouTube Studio bulk uploader and scheduler powered by Python &amp; Playwright CDP. Reads numbered videos (1.mp4, 2.mp4, ...) and schedules from title.txt, auto-detects Studio date/time locales, and supports scheduled or immediate publishing with persistent login.


# YT Studio Auto Uploader & Scheduler automates uploading and scheduling (or immediately publishing) batches of videos and Shorts through YouTube Studio without using YouTube Data API quotas. Drop numbered files into Videos/, add title:Date:month:year:Hours:Minutes entries in title.txt, sign into Brave/Chrome/Edge once in a persistent local profile, and let the script handle file injection, metadata, audience flags, "Saving…" synchronization, resume-on-interrupt progress tracking, and draft verification.
