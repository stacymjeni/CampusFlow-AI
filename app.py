import re
from datetime import date, datetime, time

import streamlit as st

# ----------------------
# PAGE CONFIGURATION (must be the first Streamlit call)
# ----------------------
st.set_page_config(page_title="CampusFlow AI", page_icon="🎓", layout="wide")

# ----------------------
# STUDENT MEMORY
# ----------------------
if "tasks" not in st.session_state:
    st.session_state.tasks = []

if "notices" not in st.session_state:
    st.session_state.notices = []

# ----------------------
# DATE HELPERS
# ----------------------
MONTHS = (
    "January|February|March|April|May|June|July|"
    "August|September|October|November|December"
)

DATE_PATTERN = (
    rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{MONTHS})\s+\d{{4}}\b"
    rf"|\b(?:{MONTHS})\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}\b"
)

DATE_FORMATS = ["%d %B %Y", "%B %d, %Y", "%B %d %Y"]


def parse_date(text):
    """Turn a date string like '12 September 2026' into a date object (or None)."""
    cleaned = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", text.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned)
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


# ----------------------------------
# NOTICE AGENT: RULE-BASED ANALYSIS
# ----------------------------------

# Each match marks the start of a new event (and captures its name)
EVENT_PATTERN = re.compile(
    r"(?:invited to attend|invited to|attendance at|register for)\s+"
    r"(?:the\s+)?(.+?)"
    r"(?=\s+(?:on|at|in)\s+|[,.;]|$)",
    re.IGNORECASE,
)

TIME_PATTERN = r"\b\d{1,2}(?::\d{2})?\s*(?:AM|PM)\b"

VENUE_PATTERN = (
    r"\b(?:in|at)\s+(?:the\s+)?"
    r"((?:[A-Z][A-Za-z0-9'\-]*\s+)*(?:Hall|Room|Auditorium|Center|Centre|Library|Building)"
    r"(?:\s+(?:\d+[A-Za-z]?|[A-Z]\b))?)\b"
)

AUDIENCE_PATTERN = (
    r"\b(all\s+(?:\w+\s+){0,2}?(?:students|staff|faculty)"
    r"|(?:\w+[- ]year|undergraduate|postgraduate|graduate)\s+students)\b"
)

ACTION_PATTERN = (
    r"\b(should|must|bring|carry|submit|register|attend|compulsory|required)\b"
)

NOT_SPECIFIED = "Not specified"


def _get(match, group=0):
    return match.group(group) if match else NOT_SPECIFIED


def _extract_actions(text):
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    return [
        s.strip()
        for s in sentences
        if s.strip() and re.search(ACTION_PATTERN, s, re.IGNORECASE)
    ]


def _has_details(text):
    """True if the segment has a date, time or venue of its own."""
    return bool(
        re.search(DATE_PATTERN, text, re.IGNORECASE)
        or re.search(TIME_PATTERN, text, re.IGNORECASE)
        or re.search(VENUE_PATTERN, text)
    )


def _find_audience(text):
    return (
        re.search(AUDIENCE_PATTERN, text, re.IGNORECASE)
        or re.search(r"\b(students|staff|faculty)\b", text, re.IGNORECASE)
    )


def _analyze_segment(segment, fallback_audience, shared_actions):
    event_match = EVENT_PATTERN.search(segment)
    date_match = re.search(DATE_PATTERN, segment, re.IGNORECASE)
    time_match = re.search(TIME_PATTERN, segment, re.IGNORECASE)
    venue_match = re.search(VENUE_PATTERN, segment)
    audience_match = _find_audience(segment)

    actions = shared_actions + _extract_actions(segment)

    return {
        "event": event_match.group(1).strip() if event_match else _fallback_title(segment),
        "date": _get(date_match),
        "time": _get(time_match),
        "venue": _get(venue_match, 1),
        "audience": _get(audience_match, 1) if audience_match else fallback_audience,
        "actions": actions or ["No specific actions identified"],
    }


def analyze_notice(notice):
    """Return a list of event dicts, one per event found in ONE notice."""
    notice = re.sub(r"\s+", " ", notice).strip()
    anchors = list(EVENT_PATTERN.finditer(notice))

    # No recognisable trigger: treat the whole notice as a single event
    if not anchors:
        return [_analyze_segment(notice, _get(_find_audience(notice), 1), [])]

    starts = [m.start() for m in anchors]
    ends = starts[1:] + [len(notice)]

    # Text before the first event applies to all events
    preamble = notice[: starts[0]]
    shared_actions = _extract_actions(preamble)

    # Audience stated anywhere in the notice is the default for every event
    notice_audience = _get(_find_audience(notice), 1)

    # Cut into segments, folding detail-less ones into the previous event
    segments = []
    for s, e in zip(starts, ends):
        seg = notice[s:e]
        if segments and not _has_details(seg):
            segments[-1] += " " + seg
        else:
            segments.append(seg)

    return [_analyze_segment(seg, notice_audience, shared_actions) for seg in segments]


def _fallback_title(segment):
    """Use the first sentence as the event title when no trigger phrase matched."""
    first = re.split(r"(?<=[.!?])\s+", segment.strip(), maxsplit=1)[0]
    first = re.sub(r"\s+", " ", first).strip(" .")
    if not first:
        return NOT_SPECIFIED
    return first if len(first) <= 80 else first[:77].rstrip() + "..."


# ----------------------------------
# MULTI-NOTICE SPLITTING
# ----------------------------------
# A line made only of --- or === or *** (3 or more)
SEPARATOR_RE = re.compile(r"^[ \t]*(?:-{3,}|={3,}|\*{3,}|_{3,})[ \t]*$", re.MULTILINE)

# "Notice 1", "Announcement 2:", "Circular #3 -" at the start of a line
NOTICE_HEADER_RE = re.compile(
    r"^[ \t]*(?:notice|announcement|circular|memo)[ \t]*(?:no\.?|number|#)?[ \t]*\d+"
    r"[ \t]*(?:[:.)\-\u2013]+|$)[ \t]*",
    re.IGNORECASE | re.MULTILINE,
)

# "1. ", "2) ", "- ", "* " at the start of a line
LIST_MARKER_RE = re.compile(r"^[ \t]*(?:\d{1,3}[.)]|[-\u2022*])[ \t]+(?=\S)", re.MULTILINE)
LEADING_MARKER_RE = re.compile(r"^\s*(?:\d{1,3}[.)]|[-\u2022*])\s+")


def _split_at_matches(text, regex):
    """Split text at each regex match, dropping the matched marker itself."""
    matches = list(regex.finditer(text))
    if not matches:
        return []
    chunks = []
    lead = text[: matches[0].start()].strip()
    if lead:
        chunks.append(lead)
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        chunks.append(text[m.end():end].strip())
    return [c for c in chunks if c]


def _starts_a_notice(chunk):
    """True if the chunk looks like a notice on its own (trigger phrase or date/time/venue)."""
    return bool(EVENT_PATTERN.search(chunk) or _has_details(chunk))


def _merge_continuations(chunks, require_punct=False):
    """Glue chunks that are only a continuation (e.g. '1. Bring your ID') onto the previous one."""
    merged = []
    for chunk in chunks:
        if merged and not _starts_a_notice(chunk):
            merged[-1] += "\n" + chunk
        elif merged and require_punct and not re.search(r"[.!?:]\s*$", merged[-1]):
            merged[-1] += "\n" + chunk  # previous line was cut mid-sentence
        else:
            merged.append(chunk)
    return merged


def split_notices(text):
    """Split pasted text into separate notices (a list of strings).

    Tried in order, first one that finds 2+ notices wins:
      1. separator lines  (---, ===, ***)
      2. headers          (Notice 1, Announcement 2, ...)
      3. blank lines
      4. numbered / bulleted items
      5. one notice per line
    Otherwise the whole text is one notice.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []

    def clean(chunks):
        return [c.strip() for c in chunks if c and c.strip()]

    parts = clean(SEPARATOR_RE.split(text))
    if len(parts) > 1:
        return parts

    parts = _split_at_matches(text, NOTICE_HEADER_RE)
    if len(parts) > 1:
        return parts

    parts = clean(re.split(r"\n\s*\n", text))
    if len(parts) > 1:
        return [LEADING_MARKER_RE.sub("", p, count=1) for p in parts]

    parts = _merge_continuations(_split_at_matches(text, LIST_MARKER_RE))
    if len(parts) > 1:
        return parts

    parts = _merge_continuations(clean(text.split("\n")), require_punct=True)
    if len(parts) > 1:
        return parts

    return [text]


def analyze_notices(text):
    """Split pasted text into notices and analyse each one separately.

    Returns [{"number": 1, "text": "...", "events": [event dicts]}, ...]
    """
    return [
        {"number": n, "text": notice_text, "events": analyze_notice(notice_text)}
        for n, notice_text in enumerate(split_notices(text), start=1)
    ]


# ----------------------
# DEADLINE HELPERS
# ----------------------
def get_deadline_status(task_date):
    """Return 'Overdue', 'Due soon', 'Upcoming' or 'No date'."""
    if isinstance(task_date, str):
        task_date = parse_date(task_date)
    if task_date is None:
        return "No date"

    days_left = (task_date - date.today()).days
    if days_left < 0:
        return "Overdue"
    if days_left <= 3:
        return "Due soon"
    return "Upcoming"


# ----------------------
# PRIORITY ENGINE
# ----------------------
# Lower rank = needs attention sooner
PRIORITY_RANK = {"Overdue": 0, "High": 1, "Medium": 2, "Low": 3, "No date": 4}

PRIORITY_HEADINGS = {
    "Overdue": "🔴 Overdue",
    "High": "🔴 High priority",
    "Medium": "🟡 Medium priority",
    "Low": "🟢 Low priority",
    "No date": "⚪ No date found",
}


def get_priority(task_date):
    """Return (priority, days_left) for a task date (string or date).

    Overdue : the deadline has already passed (shown first)
    High    : due today or tomorrow
    Medium  : due in 2-3 days
    Low     : due in more than 3 days
    No date : no usable date, so it can't be ranked
    """
    if isinstance(task_date, str):
        task_date = parse_date(task_date)
    if task_date is None:
        return "No date", None

    days_left = (task_date - date.today()).days
    if days_left < 0:
        return "Overdue", days_left
    if days_left <= 1:
        return "High", days_left
    if days_left <= 3:
        return "Medium", days_left
    return "Low", days_left


def describe_days_left(days_left):
    if days_left is None:
        return ""
    if days_left < 0:
        n = abs(days_left)
        return f"{n} day{'s' if n != 1 else ''} ago"
    if days_left == 0:
        return "due today"
    if days_left == 1:
        return "due tomorrow"
    return f"due in {days_left} days"


def parse_time(text):
    """Turn '10:00 AM' / '7PM' into a time object (or None)."""
    cleaned = re.sub(r"\s*(AM|PM)$", r" \1", text.strip().upper())
    for fmt in ("%I:%M %p", "%I %p"):
        try:
            return datetime.strptime(cleaned, fmt).time()
        except ValueError:
            continue
    return None


def get_prioritised_tasks(tasks):
    """Return [(original_index, task, priority, days_left)], most urgent first.

    Order: open tasks before completed ones, then by priority, then by date
    (earliest first), then by start time. The original index is kept so
    widget keys and callbacks still point at the right task.
    """
    ranked = []
    for index, task in enumerate(tasks):
        priority, days_left = get_priority(task["date"])
        task_time = parse_time(task["time"]) or time.max
        sort_key = (
            task["completed"],
            PRIORITY_RANK[priority],
            days_left if days_left is not None else 0,
            task_time,
        )
        ranked.append((sort_key, index, task, priority, days_left))

    ranked.sort(key=lambda r: r[0])
    return [(i, t, p, d) for _, i, t, p, d in ranked]


def get_notification_summary(tasks):
    """Count open tasks by priority."""
    counts = {"Overdue": 0, "High": 0, "Medium": 0, "Low": 0}
    for task in tasks:
        if task["completed"]:
            continue  # finished tasks don't need a notification
        priority, _ = get_priority(task["date"])
        if priority in counts:
            counts[priority] += 1
    return counts


def show_priority(priority, days_left):
    """Display a coloured priority badge."""
    when = describe_days_left(days_left)
    if priority == "Overdue":
        st.error(f"🔴 OVERDUE · {when}")
    elif priority == "High":
        st.error(f"🔴 High priority · {when}")
    elif priority == "Medium":
        st.warning(f"🟡 Medium priority · {when}")
    elif priority == "Low":
        st.success(f"🟢 Low priority · {when}")
    else:
        st.info("⚪ No date found · can't be prioritised")


def toggle_task(index):
    """Callback: sync a checkbox with the task's 'completed' value."""
    st.session_state.tasks[index]["completed"] = st.session_state[f"done_{index}"]


# ----------------------
# SIDEBAR NAVIGATION
# ----------------------
st.sidebar.title("🎓 CampusFlow AI")

page = st.sidebar.radio(
    "Navigation",
    ["Dashboard", "Notice Reader", "Smart Planner", "Student Memory"],
)

st.sidebar.caption("Demo Mode | Rule-based analysis")

# ----------------------
# DASHBOARD
# ----------------------
if page == "Dashboard":
    st.title("🎓 CampusFlow AI")
    st.subheader("Welcome to your Student Dashboard")
    st.write(
        "Your intelligent assistant for managing campus activities, "
        "deadlines, announcements and tasks."
    )

    tasks = st.session_state.tasks
    pending = sum(1 for t in tasks if not t["completed"])

    col1, col2 = st.columns(2)
    col1.metric("Saved Tasks", len(tasks))
    col2.metric("Pending Tasks", pending)

    st.subheader("📭 Notification Summary")
    counts = get_notification_summary(tasks)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("🔴 Overdue", counts["Overdue"])
    c2.metric("🔴 High", counts["High"])
    c3.metric("🟡 Medium", counts["Medium"])
    c4.metric("🟢 Low", counts["Low"])

    st.subheader("📊 Your Progress")
    if tasks:
        completed = len(tasks) - pending
        st.progress(completed / len(tasks))
        st.write(f"{completed} of {len(tasks)} tasks completed")
    else:
        st.info("No tasks available yet.")

    st.subheader("🚨 Needs Attention First")
    open_ranked = [r for r in get_prioritised_tasks(tasks) if not r[1]["completed"]]
    if open_ranked:
        for _, task, priority, days_left in open_ranked[:5]:
            st.write(f"**{task['event']}** · {task['date']} · {task['time']}")
            show_priority(priority, days_left)
        if len(open_ranked) > 5:
            st.caption(f"+ {len(open_ranked) - 5} more in Smart Planner")
    else:
        st.info("Nothing needs your attention right now.")

    st.info("Visit Notice Reader to analyse a campus announcement.")

# ----------------------
# NOTICE READER
# ----------------------
elif page == "Notice Reader":
    st.title("📢 Campus Notice Reader")
    st.write(
        "Paste one or more campus announcements below. "
        "Each notice is analysed separately."
    )
    st.caption(
        "Tip: separate notices with a blank line, a line of ---, "
        "or label them Notice 1, Notice 2, ..."
    )

    notice_text = st.text_area(
        "Campus announcements:",
        height=260,
        placeholder="Paste one or more campus announcements here...",
    )

    if st.button("Analyze Notices"):
        if notice_text.strip():
            with st.spinner("Notice Agent is analysing..."):
                st.session_state.notices = analyze_notices(notice_text)
            # Clear old confirmation checkboxes so they don't carry over
            for key in [k for k in st.session_state if str(k).startswith("confirm_")]:
                del st.session_state[key]
            st.success("Analysis completed!")
        else:
            st.warning("Please paste an announcement first.")

    notices = st.session_state.notices

    if notices:
        total_events = sum(len(n["events"]) for n in notices)
        m1, m2 = st.columns(2)
        m1.metric("Notices found", len(notices))
        m2.metric("Events found", total_events)

        for notice in notices:
            n = notice["number"]
            events = notice["events"]

            with st.expander(f"📄 Notice {n} · {len(events)} event(s)", expanded=True):
                preview = re.sub(r"\s+", " ", notice["text"])
                st.caption(preview if len(preview) <= 200 else preview[:197] + "...")

                for e, result in enumerate(events, start=1):
                    label = f"Notice {n}" if len(events) == 1 else f"Notice {n} · Event {e}"
                    st.markdown(f"#### {label}")
                    st.write("**Event:**", result["event"])
                    st.write("**Date:**", result["date"])
                    st.write("**Time:**", result["time"])
                    st.write("**Venue:**", result["venue"])
                    st.write("**Audience:**", result["audience"])

                    st.write("**Required actions:**")
                    for action in result["actions"]:
                        st.write(f"- {action}")

                    date_confirmed = True
                    if result["date"] != NOT_SPECIFIED:
                        date_confirmed = st.checkbox(
                            "I have checked and confirmed the extracted date.",
                            key=f"confirm_{n}_{e}",
                        )

                    if st.button("Save to My Planner", key=f"save_{n}_{e}"):
                        new_task = {
                            "event": result["event"],
                            "date": result["date"],
                            "time": result["time"],
                            "venue": result["venue"],
                            "completed": False,
                        }
                        if not date_confirmed:
                            st.warning("Please confirm the date before saving.")
                        elif any(
                            t["event"] == new_task["event"]
                            and t["date"] == new_task["date"]
                            and t["time"] == new_task["time"]
                            and t["venue"] == new_task["venue"]
                            for t in st.session_state.tasks
                        ):
                            st.info("This event is already in your planner.")
                        else:
                            st.session_state.tasks.append(new_task)
                            st.success("Task saved to your planner!")

                    if e < len(events):
                        st.divider()

# ----------------------
# SMART PLANNER
# ----------------------
elif page == "Smart Planner":
    st.title("📅 Smart Planner")
    st.caption(
        "Most urgent first · High: due today or tomorrow · "
        "Medium: due in 2-3 days · Low: more than 3 days away"
    )

    if not st.session_state.tasks:
        st.info("No tasks saved yet. Visit Notice Reader to add one.")
    else:
        current_group = None
        for i, task, priority, days_left in get_prioritised_tasks(st.session_state.tasks):
            group = "✅ Completed" if task["completed"] else PRIORITY_HEADINGS[priority]
            if group != current_group:
                st.subheader(group)
                current_group = group

            st.write(f"**{task['event']}**")
            st.write("Date:", task["date"])
            st.write("Time:", task["time"])
            st.write("Venue:", task["venue"])
            if not task["completed"]:
                show_priority(priority, days_left)

            st.checkbox(
                "Completed",
                value=task["completed"],
                key=f"done_{i}",
                on_change=toggle_task,
                args=(i,),
            )
            st.divider()

# ----------------------
# STUDENT MEMORY
# ----------------------
elif page == "Student Memory":
    st.title("🧠 Student Memory")
    st.write("Your saved campus activities.")

    if not st.session_state.tasks:
        st.info("Your saved activities will appear here.")
    else:
        for task in st.session_state.tasks:
            status = "Completed" if task["completed"] else "Pending"
            st.write(f"**{task['event']}**")
            st.write("Date:", task["date"])
            st.write("Venue:", task["venue"])
            st.write("Status:", status)
            st.divider()