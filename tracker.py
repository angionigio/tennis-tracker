"""Tennis course tracker.

Reads the coaching page, finds every ClubSpark booking link, and sends a phone
alert (through ntfy) for any link it has not seen before.

It uses only Python's standard library, so there is nothing to install.
"""

import json
import os
import re
import sys
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

PAGE_URL = "https://southeastlondontennis.com/book-adult-tennis-coaching/"
SEEN_FILE = Path("seen.json")  # the tracker's memory between runs

# Every booking link ends in a unique ID, for example:
# https://clubspark.lta.org.uk/SELondonTennis/Coaching/Book/f8bda9ea-ea8a-...
BOOKING_LINK = re.compile(
    r"clubspark\.lta\.org\.uk/.*/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})",
    re.IGNORECASE,
)


class CourseParser(HTMLParser):
    """Walks through the page and collects {course ID: {url, details}}."""

    def __init__(self):
        super().__init__()
        self.courses = {}
        self.text = []  # words read since the last booking link
        self.in_booking_link = False
        self.hidden = 0  # above 0 while inside <script> or <style>

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1
        if tag != "a":
            return
        url = dict(attrs).get("href") or ""
        match = BOOKING_LINK.search(url)
        if match:
            # The text just before a "Book" button should describe the course.
            details = " ".join(" ".join(self.text).split())[-200:]
            self.courses.setdefault(
                match.group(1).lower(), {"url": url, "details": details}
            )
            self.text = []
            self.in_booking_link = True

    def handle_endtag(self, tag):
        if tag == "a":
            self.in_booking_link = False
        if tag in ("script", "style") and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden and not self.in_booking_link:
            self.text.append(data)


def find_courses(html):
    parser = CourseParser()
    parser.feed(html)
    return parser.courses


def download_page():
    request = urllib.request.Request(
        PAGE_URL, headers={"User-Agent": "Mozilla/5.0 (personal course tracker)"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", errors="replace")


def send_alert(title, message, link):
    body = {
        "topic": os.environ["NTFY_TOPIC"],
        "title": title,
        "message": message,
        "click": link,  # opens when you tap the notification
    }
    request = urllib.request.Request(
        "https://ntfy.sh/",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    urllib.request.urlopen(request, timeout=30).close()


def save(seen):
    SEEN_FILE.write_text(json.dumps(seen, indent=2, ensure_ascii=False) + "\n", "utf-8")


def main():
    if not os.environ.get("NTFY_TOPIC"):
        sys.exit("NTFY_TOPIC is empty. Add it as a repository secret.")

    courses = find_courses(download_page())
    print(f"Found {len(courses)} courses on the page.")

    # No courses at all almost certainly means the page changed or blocked us.
    # Stop with an error rather than quietly reporting "nothing new".
    if not courses:
        sys.exit("No booking links found, so this check can't be trusted.")

    # First run: remember what is there now and confirm that alerts work.
    if not SEEN_FILE.exists():
        send_alert(
            "Tennis tracker is on",
            f"Watching {len(courses)} courses. You'll hear about new ones.",
            PAGE_URL,
        )
        save(courses)
        return

    seen = json.loads(SEEN_FILE.read_text("utf-8"))
    new_ids = [course_id for course_id in courses if course_id not in seen]
    print(f"{len(new_ids)} new.")

    for course_id in new_ids:
        course = courses[course_id]
        send_alert(
            "New tennis course",
            course["details"] or "Tap to see it on ClubSpark.",
            course["url"],
        )
        # Saved only after the alert went out, so a failed alert is retried.
        seen[course_id] = course
        save(seen)


if __name__ == "__main__":
    main()
