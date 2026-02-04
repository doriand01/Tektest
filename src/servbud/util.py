from datetime import datetime
from typing import List, Optional, Dict
from requests import get, post

import json
import re

from fpdf import FPDF

from servbud.engine.core import ServiceTag


def dismiss_by_clicking_center(driver, wait):
    # Wait until page is at least rendered
    wait.until(lambda d: d.execute_script("return document.readyState") in ("interactive", "complete"))

    # Force a consistent viewport (important in headless)
    try:
        driver.set_window_size(1400, 900)
    except Exception:
        pass

    # Dispatch a real mouse click at the center of the viewport
    driver.execute_script("""
        const x = Math.floor(window.innerWidth / 2);
        const y = Math.floor(window.innerHeight / 2);

        const target = document.elementFromPoint(x, y) || document.body;

        const eventOpts = {
            bubbles: true,
            cancelable: true,
            view: window,
            clientX: x,
            clientY: y
        };

        ['mousedown', 'mouseup', 'click'].forEach(type => {
            target.dispatchEvent(new MouseEvent(type, eventOpts));
        });
    """)

MAINTENANCE_SCHEDULE_MAP: Dict[ServiceTag, int] = {
    ServiceTag.ENGINE_PERFORMANCE: 10_000,
    ServiceTag.FUEL_SYSTEM: 15_000,
    ServiceTag.TIRE_BALANCE: 6_000,
    ServiceTag.TIRE_ROTATION: 6_000,
    ServiceTag.WHEEL_ALIGNMENT: 15_000,
    ServiceTag.CLIMATE_CONTROL_SERVICE: 15_000,
    ServiceTag.COOLANT_FLUSH: 30_000,
    ServiceTag.BRAKE_FLUSH: 30_000,
    ServiceTag.BATTERY_CHANGED: 30_000,
    ServiceTag.FRONT_OR_REAR_PADS_REPLACED: 30_000,
    ServiceTag.FRONT_OR_REAR_ROTORS_REPLACED: 30_000,
    ServiceTag.REAR_PADS_REPLACED: 30_000,
    ServiceTag.REAR_ROTORS_REPLACED: 30_000,
    ServiceTag.FRONT_PADS_REPLACED: 30_000,
    ServiceTag.FRONT_ROTORS_REPLACED: 30_000,
    ServiceTag.TRANSMISSION_FLUSH: 30_000,
    ServiceTag.POWER_STEERING_FLUSH: 30_000,
    ServiceTag.DIFFERENTIAL_FLUSH: 30_000,
    ServiceTag.DRIVE_SERPENTINE_BELT: 60_000,
    ServiceTag.TIMING_BELT_CHAIN: 60_000,
    ServiceTag.OIL_CHANGE: 5_000,
    ServiceTag.ENGINE_AIR_FILTER: 15_000,
    ServiceTag.CABIN_AIR_FILTER: 15_000,
}

BOLD_RE = re.compile(r"\*\*(.*?)\*\*")
ITALIC_RE = re.compile(r"\*(.*?)\*")
def render_inline_markdown(pdf: FPDF, line: str):
    pos = 0
    while pos < len(line):
        bold = BOLD_RE.search(line, pos)
        italic = ITALIC_RE.search(line, pos)

        next_match = min(
            [m for m in [bold, italic] if m],
            key=lambda m: m.start(),
            default=None
        )

        if not next_match:
            pdf.set_font("DejaVu", "", 12)
            pdf.write(6, line[pos:])
            break

        if next_match.start() > pos:
            pdf.set_font("DejaVu", "", 12)
            pdf.write(6, line[pos:next_match.start()])

        content = next_match.group(1)

        if next_match is bold:
            pdf.set_font("DejaVu", "B", 12)
        else:
            pdf.set_font("DejaVu", "I", 12)

        pdf.write(6, content)
        pos = next_match.end()

def render_markdown(pdf: FPDF, text: str):
    bullet_w = 5
    line_h = 6

    for line in text.split("\n"):
        line = line.rstrip()

        if not line:
            pdf.ln(4)
            continue

        # Bullet point
        if line.startswith("- "):
            # If we're too close to the right edge, go to next line first
            if pdf.w - pdf.r_margin - pdf.get_x() < (bullet_w + 10):
                pdf.ln(line_h)
                pdf.set_x(pdf.l_margin)

            x0 = pdf.get_x()
            y0 = pdf.get_y()

            # draw bullet
            pdf.cell(bullet_w, line_h, "•")

            # draw wrapped text in the remaining page width (explicit width, not 0)
            usable_w = pdf.w - pdf.l_margin - pdf.r_margin
            pdf.set_xy(x0 + bullet_w, y0)
            pdf.multi_cell(usable_w - bullet_w, line_h, line[2:])

            # after multi_cell we're already at next line; ensure left margin
            pdf.set_x(pdf.l_margin)
            continue

        # Bold-only line (header)
        if line.startswith("**") and line.endswith("**"):
            pdf.set_font("DejaVu", "B", 13)
            pdf.multi_cell(0, 8, line.strip("*"))
            pdf.ln(2)
            pdf.set_font("DejaVu", "", 12)
            pdf.set_x(pdf.l_margin)
            continue

        render_inline_markdown(pdf, line)
        pdf.ln(line_h)
        pdf.set_x(pdf.l_margin)

def estimate_missing_mileage(events, *, fallback_miles_per_day: float = 30.0):
    """
    Mutates events in-place: replaces event.mileage == -1 with an estimated int mileage.
    Assumes events have .date (datetime) and .mileage (int, -1 means unknown).
    """
    events[:] = [e for e in events if e is not None]
    if not events:
        return events

    # Sort by date (important!)
    events.sort(key=lambda e: e.date)

    dates = [e.date for e in events]
    miles = [e.mileage for e in events]

    # 1) Compute a GLOBAL avg miles/day from all consecutive known mileage pairs
    known_idx = [i for i, m in enumerate(miles) if m != -1]
    if len(known_idx) >= 2:
        total_miles = 0.0
        total_days = 0.0
        for i1, i2 in zip(known_idx, known_idx[1:]):
            d_days = (dates[i2] - dates[i1]).days
            dm = miles[i2] - miles[i1]
            if d_days > 0 and dm >= 0:
                total_miles += dm
                total_days += d_days
        global_rate = (total_miles / total_days) if total_days > 0 else fallback_miles_per_day
    else:
        global_rate = fallback_miles_per_day

    # Precompute nearest known behind/ahead for each index
    prev_known = [None] * len(events)
    next_known = [None] * len(events)

    last = None
    for i in range(len(events)):
        if miles[i] != -1:
            last = i
        prev_known[i] = last

    nxt = None
    for i in range(len(events) - 1, -1, -1):
        if miles[i] != -1:
            nxt = i
        next_known[i] = nxt

    # 2) Fill each missing mileage
    for i in range(len(events)):
        if miles[i] != -1:
            continue

        pk = prev_known[i]
        nk = next_known[i]

        # Interpolate if we have both sides
        if pk is not None and nk is not None and pk != nk:
            days_span = (dates[nk] - dates[pk]).days
            days_into = (dates[i] - dates[pk]).days
            if days_span > 0:
                m_prev = miles[pk]
                m_next = miles[nk]
                # linear interpolation
                est = round(m_prev + (days_into / days_span) * (m_next - m_prev))
            else:
                # Same-day; fall back to rate
                est = round(miles[pk] + days_into * global_rate)

        # Extrapolate before first known
        elif nk is not None:
            days_back = (dates[nk] - dates[i]).days
            est = round(miles[nk] - days_back * global_rate)

        # Extrapolate after last known
        elif pk is not None:
            days_forward = (dates[i] - dates[pk]).days
            est = round(miles[pk] + days_forward * global_rate)

        # No known at all (should only happen if list empty or all -1)
        else:
            est = 0

        if est < 0:
            est = 0

        miles[i] = int(est)
        events[i].mileage = int(est)  # mutate the object

    # Optional: enforce non-decreasing mileage by date (guards against weird data)
    last_m = None
    for e in events:
        if e.mileage == -1:
            continue
        if last_m is not None and e.mileage < last_m:
            e.mileage = last_m
        last_m = e.mileage

    return events

def generate_chatgpt_report(status):
    dumped_status = status.dump_status()
    input_json = {
        "role": "system",
        "content": {
            "metadata": dumped_status,
        },
        "instructions": "Based on the provided vehicle service history metadata,"
                        "recommend services to be performed soon based on "
                        "the maintenance history and standard maintenance schedules."
                        "Summarize important recommendations as concisely as possible."
                        "Prioritize recommendations for service items where data is available."
                        "If 'VERIFY_IF_SELF_SERVICED_OR_MISSING_RECORDS' status is encountered,"
                        "tell the advisor to verify if records are missing or if the customer performed the service themselves."
                        "DO NOT SPEAK IN FIRST PERSON."

    }


    # REMOVE HARDCODED API KEY WHEN GOING TO PRODUCTION.
    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer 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"
    }
    payload = {
        "model": "gpt-5.1",
        "input": str(input_json),
        "temperature": 0.1
    }

    response = post(
        "https://api.openai.com/v1/responses",
        headers=headers,
        json=payload
    )
    return response



