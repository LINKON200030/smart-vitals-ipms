# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Clinician dashboard (R8, Output 2): who needs attention now, the trend behind it, and how far the data can be trusted.

It is a separate service that only talks to the API: it never reads the database.

Look and feel ("Grey"): a calm black-and-white layout with a sidebar, a top bar and a light/dark switch. Colour is kept
for one job only, the patient's status: red = act now, amber = review, grey = the data cannot be trusted, green = stable,
and colour always comes with a word. Only live signals move: a pulsing dot on a reading less than three minutes old and
a heart that beats at the patient's real, latest heart rate. No waveform is ever invented, and all motion stops when the
computer asks for reduced motion.

Run:  streamlit run dashboard/app.py      (needs the API; set API_URL if it is not on localhost:8000)
"""
from __future__ import annotations

import os
import re
from datetime import timedelta

import pandas as pd
import sys

import requests
import streamlit as st

from smartvitals.features import with_gaps

API = os.getenv("API_URL", "http://localhost:8000")
# The fields this dashboard relies on from GET /board. The API's tests check it still sends them
# (a consumer-driven contract test: tests/test_week9.py).
NEEDS_FROM_PATIENTS = ["id", "status", "risk_group", "conditions", "last_reading", "open_alerts", "open_reviews",
                       "personal_limits", "data_quality", "spo2_scale", "age", "strip"]
VITALS = {"heart_rate": ("Heart rate", "bpm"), "spo2": ("SpO2", "%"), "systolic_bp": ("Systolic BP", "mmHg"),
          "diastolic_bp": ("Diastolic BP", "mmHg"), "temperature": ("Temperature", "°C"), "glucose": ("Glucose", "mmol/L")}
SHORT = {"heart_rate": "HR", "spo2": "SpO2", "systolic_bp": "SBP", "diastolic_bp": "DBP", "temperature": "TEMP", "glucose": "GLU"}

st.set_page_config(page_title="Smart Vitals · Triage board", page_icon="🩺", layout="wide")
DARK = st.session_state.get("theme") == "Dark"

# Two palettes, one layout. Only the status colours carry meaning.
THEMES = {
    False: dict(bg="#FAFAFA", card="#FFFFFF", card2="#F4F4F5", line="rgba(0,0,0,0.08)", ink="#18181B",
                muted="rgba(24,24,27,0.58)", faint="rgba(24,24,27,0.32)", red="#DC2626", amber="#D97706", green="#16A34A",
                grey="#71717A", redsoft="#FFFFFF", screen="#FFFFFF", shadow="0 10px 30px -22px rgba(0,0,0,.25)"),
    True: dict(bg="#09090B", card="#141416", card2="#1C1C1F", line="rgba(255,255,255,0.08)", ink="#FAFAFA",
               muted="rgba(250,250,250,0.58)", faint="rgba(250,250,250,0.32)", red="#EF4444", amber="#F59E0B",
               green="#22C55E", grey="#A1A1AA", redsoft="#141416", screen="#0E0E10", shadow="0 18px 40px -28px rgba(0,0,0,.9)"),
}
T = THEMES[DARK]
INK, MUTED, GRID = T["ink"], T["muted"], T["line"]
RED, AMBER, GREEN, GREY = T["red"], T["amber"], T["green"], T["grey"]
TONE = {"Critical": RED, "Warning": AMBER, "Normal": GREEN, "No data": GREY}
LANES = [("act", "Act now", RED, "Paged · needs you"), ("review", "Review", AMBER, "Look when you can"),
         ("data", "Check data", AMBER, "Sensor problem"), ("stable", "Stable", GREEN, "No action needed")]
HEART_PATH = ("M12 21s-7.5-4.6-9.6-9.4C.9 7.9 3.2 4 7 4c2.1 0 3.6 1.1 5 3 1.4-1.9 2.9-3 5-3 3.8 0 6.1 3.9 4.6 7.6"
              "C19.5 16.4 12 21 12 21z")
# The brand mark: a stylised heartbeat that draws itself. It is a logo, never patient data.
ECG = ('<svg class="sv-ecg" viewBox="0 0 120 34" aria-hidden="true"><path pathLength="100" d="M2 19 H14 Q17 13 20 19 H30 '
       'L33 23 L38 3 L43 31 L47 19 H60 Q67 10 74 19 H118" fill="none" stroke="currentColor" stroke-width="2.6" '
       'stroke-linecap="round" stroke-linejoin="round"/></svg>')
LOGO = f'<span class="sv-logo"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="{HEART_PATH}"/></svg></span>'

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=Sora:wght@600;700&display=swap');
:root {--bg:%(bg)s; --card:%(card)s; --card2:%(card2)s; --line:%(line)s; --ink:%(ink)s; --muted:%(muted)s; --faint:%(faint)s;
       --red:%(red)s; --amber:%(amber)s; --green:%(green)s; --grey:%(grey)s; --redsoft:%(redsoft)s; --screen:%(screen)s;
       --shadow:%(shadow)s; --font:'Plus Jakarta Sans','Inter',system-ui,-apple-system,'Segoe UI',sans-serif;}
.stApp {background: var(--bg); color: var(--ink);}
[data-testid="stAppViewContainer"], [data-testid="stMain"], .stMain {background: transparent !important;}
header[data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stDecoration"], #MainMenu, footer {display: none !important;}
.block-container {padding: 1rem 1.2rem 2rem; max-width: 1680px;}
div[data-stale="true"] {opacity: 1 !important; transition: none !important;}
.stApp :is(p, span, div, label, button, input, textarea, li, td, th, h1, h2, h3, h4, small, b):not([data-testid="stIconMaterial"]) {font-family: var(--font);}
.stApp :is(p, li, label, h1, h2, h3, h4, strong) {color: var(--ink);}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {color: var(--muted) !important;}

/* Cards */
.st-key-side, .st-key-topbar, [class*="st-key-tile-"], [class*="st-key-card-"], [class*="st-key-panel-"], [data-testid="stForm"],
[data-testid="stMetric"], .sv-lane, .sv-card {background: var(--card); border: 1px solid var(--line) !important; border-radius: 20px;
  box-shadow: var(--shadow);}
[class*="st-key-tile-"], [class*="st-key-card-"], [class*="st-key-panel-"] {padding: 16px 18px 14px; gap: .5rem;}
[data-testid="stMetric"] {padding: 12px 16px; border-radius: 16px;}
[data-testid="stForm"] {padding: 18px 22px;}

/* Sidebar */
.st-key-side {position: sticky; top: 16px; padding: 18px 12px; min-height: calc(100vh - 40px); gap: .4rem; border-radius: 24px;}
.sv-brand {display: flex; align-items: center; gap: 10px; font-weight: 800; font-size: 1.1rem; letter-spacing: -.01em;
  color: var(--ink); padding: 0 6px 14px;}
.sv-logo {width: 38px; height: 38px; border-radius: 12px; display: grid; place-items: center; background: var(--ink); flex: none;}
.sv-logo svg {width: 19px; height: 19px; fill: none; stroke: var(--bg); stroke-width: 2.4; stroke-linejoin: round;
  animation: sv-beat 1.1s ease-in-out infinite;}
.st-key-side [role="radiogroup"] {gap: 4px; width: 100%%;}
.st-key-side [role="radiogroup"] > div {width: 100%%;}
.st-key-side [data-testid="stRadioOption"] {width: 100%%; margin: 0; padding: 11px 14px; border-radius: 13px; cursor: pointer; box-sizing: border-box;}
.st-key-side [data-testid="stRadioOption"] > div > div:not([data-testid]) {display: none;}
.st-key-side [data-testid="stRadioOption"] p {font-weight: 600; font-size: .92rem; color: var(--muted);}
.st-key-side [data-testid="stRadioOption"]:hover {background: var(--card2);}
.st-key-side [data-testid="stRadioOption"][data-selected="true"] {background: var(--ink);}
.st-key-side [data-testid="stRadioOption"][data-selected="true"] p {color: var(--bg) !important;}
.sv-pulse {margin-top: 18px; padding: 12px 14px; border-radius: 16px; background: var(--card2); border: 1px solid var(--line);}
.sv-pulse small {display: block; font-size: .66rem; font-weight: 800; letter-spacing: .1em; color: var(--muted);}
.sv-pulse .sv-ecg {width: 100%%; height: 34px; color: var(--green); margin: 4px 0;}
.sv-pulse span {font-size: .74rem; color: var(--muted);}
.sv-disc {font-size: .7rem; color: var(--faint); padding: 12px 6px 0; line-height: 1.5;}

/* Top bar */
.st-key-topbar {padding: 8px 10px; border-radius: 20px; margin-bottom: 6px;}
.st-key-topbar [data-testid="stTextInput"] label {display: none;}
.sv-user {display: flex; align-items: center; gap: 10px; justify-content: flex-end;}
.sv-user b {display: block; font-size: .84rem; color: var(--ink); line-height: 1.15;} .sv-user small {color: var(--muted); font-size: .72rem;}
.sv-avatar {width: 36px; height: 36px; border-radius: 50%%; display: grid; place-items: center; font-weight: 800; font-size: .76rem;
  color: var(--ink); background: var(--card2); border: 1px solid var(--line); flex: none;}
.st-key-topbar [data-testid="stButtonGroup"] button {border-radius: 999px !important; border: none !important; background: transparent !important;
  color: var(--muted) !important; box-shadow: none !important; padding: 4px 12px !important;}
.st-key-topbar [data-testid="stButtonGroup"] button[aria-checked="true"] {background: var(--ink) !important; color: var(--bg) !important;}
.st-key-topbar [data-testid="stButtonGroup"] button[aria-checked="true"] * {color: var(--bg) !important;}
.st-key-topbar [data-testid="stButtonGroup"] {background: var(--card2); border-radius: 999px; padding: 3px; width: fit-content;
  border: 1px solid var(--line);}

/* Inputs, buttons, popovers */
[data-testid="stTextInputRootElement"], [data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] > div, [data-testid="stNumberInputContainer"] {
  background: var(--card2) !important; border-color: var(--line) !important; border-radius: 13px !important;}
[data-testid="stTextInputField"], [data-baseweb="input"] input, [data-baseweb="textarea"] textarea, [data-baseweb="select"] div, [data-testid="stNumberInput"] input {
  color: var(--ink) !important; background: transparent !important; -webkit-text-fill-color: var(--ink);}
input::placeholder, textarea::placeholder {color: var(--faint) !important; -webkit-text-fill-color: var(--faint) !important;}
button[data-testid^="stBaseButton-secondary"], [data-testid="stPopover"] button {border-radius: 13px; border: 1px solid var(--line);
  background: var(--card2); color: var(--ink); font-weight: 700; box-shadow: none; transition: transform .15s ease;}
button[data-testid^="stBaseButton-secondary"]:hover, [data-testid="stPopover"] button:hover {transform: translateY(-1px);
  border-color: var(--faint); color: var(--ink);}
button[data-testid^="stBaseButton-secondary"] p, [data-testid="stPopover"] button p {color: var(--ink);}
button[data-testid^="stBaseButton-primary"] {border-radius: 13px; border: none; background: var(--ink); color: var(--bg); font-weight: 800;}
button[data-testid^="stBaseButton-primary"] p {color: var(--bg) !important;}
button[data-testid^="stBaseButton-primary"]:hover {filter: brightness(1.1); background: var(--ink); color: var(--bg);}
[class*="st-key-ack-"] button[data-testid^="stBaseButton-primary"] {background: var(--red) !important; border: none;}
[class*="st-key-ack-"] button[data-testid^="stBaseButton-primary"] p {color: #fff !important;}
[data-testid="stPopoverBody"], [data-testid="stToast"] {background: var(--card) !important; border: 1px solid var(--line);
  border-radius: 18px; box-shadow: var(--shadow);}
[data-testid="stPopoverBody"] * {color: var(--ink);}
[data-testid="stToggle"] p, [data-testid="stCheckbox"] p {font-weight: 600;}
.st-key-live label > div:nth-of-type(1) {background: var(--faint) !important;}
.st-key-live label[data-selected="true"] > div:nth-of-type(1) {background: var(--green) !important;}
.st-key-live label > div:nth-of-type(1) > div {background: #fff !important;}

/* Page titles */
.sv-hero {display: flex; align-items: center; gap: 14px; margin: 14px 4px 14px;}
.sv-hero .sv-ecg {width: 72px; height: 40px; color: var(--red); flex: none;}
.sv-ecg path {stroke-dasharray: 100; stroke-dashoffset: 100; animation: sv-draw 2.8s ease-in-out infinite;}
@keyframes sv-draw {0%% {stroke-dashoffset: 100;} 55%% {stroke-dashoffset: 0;} 100%% {stroke-dashoffset: -100;}}
.sv-title {font-size: 2.1rem; font-weight: 800; letter-spacing: -.03em; line-height: 1.1; color: var(--ink);}
.sv-sub {color: var(--muted); font-size: .84rem; margin-top: 5px;}
.sv-live {display: inline-block; width: 8px; height: 8px; border-radius: 50%%; background: var(--green); margin-right: 7px; vertical-align: 1px;
  animation: sv-live 1.8s infinite;}
@keyframes sv-live {0%% {box-shadow: 0 0 0 0 color-mix(in srgb, var(--green) 60%%, transparent);} 70%% {box-shadow: 0 0 0 8px transparent;} 100%% {box-shadow: none;}}

/* Lanes */
.sv-lane {display: flex; align-items: center; gap: 12px; padding: 14px 18px; margin-bottom: 12px; border-radius: 18px;}
.sv-lane div {flex: 1;} .sv-lane b {display: block; font-size: 1rem; font-weight: 800; color: var(--ink);}
.sv-lane small {display: block; color: var(--muted); font-size: .74rem; margin-top: 2px;}
.sv-dot {width: 10px; height: 10px; border-radius: 50%%; background: var(--c); flex: none;}
.sv-dot.sv-hot {animation: sv-ring 1.5s ease-out infinite;}
@keyframes sv-ring {0%% {box-shadow: 0 0 0 0 color-mix(in srgb, var(--c) 60%%, transparent);} 100%% {box-shadow: 0 0 0 9px transparent;}}
.sv-count {font-weight: 800; font-size: 1.7rem; line-height: 1; color: var(--ink);}
.sv-empty {color: var(--muted); font-size: .84rem; padding: 18px 8px; text-align: center; border-radius: 18px;
  border: 1.5px dashed var(--line);}

/* Patient tiles: colour only on the edge */
[class*="st-key-tile-act-"] {border-left: 4px solid var(--red) !important; background: var(--redsoft);}
[class*="st-key-tile-review-"] {border-left: 4px solid var(--amber) !important;}
[class*="st-key-tile-data-"] {border-left: 4px dashed var(--grey) !important;}
.sv-tilehead {display: flex; align-items: center; justify-content: space-between; gap: 8px;}
.sv-id {font-size: 1.3rem; font-weight: 800; letter-spacing: -.01em; color: var(--ink);}
.sv-tag {display: inline-block; vertical-align: middle; margin-left: 8px; padding: 2px 9px; border-radius: 999px; color: var(--c);
  border: 1px solid color-mix(in srgb, var(--c) 45%%, transparent); font-size: .64rem; font-weight: 800; letter-spacing: .07em; white-space: nowrap;}
.sv-heart {display: inline-flex; align-items: center; gap: 5px; color: var(--c, var(--ink)); font-weight: 800; font-size: 1.15rem; white-space: nowrap;}
.sv-heart svg {width: 17px; height: 17px; fill: none; stroke: currentColor; stroke-width: 2.4; transform-origin: center;
  animation: sv-beat var(--beat, 1s) ease-in-out infinite;}
.sv-heart i {font-style: normal; font-size: .64rem; color: var(--muted); font-weight: 700;}
.sv-heart.sv-still {color: var(--faint);} .sv-heart.sv-still svg {animation: none;}
@keyframes sv-beat {0%%, 100%% {transform: scale(1);} 12%% {transform: scale(1.28);} 24%% {transform: scale(1);} 36%% {transform: scale(1.14);} 48%% {transform: scale(1);}}
.sv-meta {color: var(--muted); font-size: .76rem; margin-top: 3px;}
.sv-monitor {margin: 10px 0 6px; padding: 6px 8px 4px; border-radius: 14px; background-color: var(--screen); border: 1px solid var(--line);
  background-image: linear-gradient(var(--line) 1px, transparent 1px), linear-gradient(90deg, var(--line) 1px, transparent 1px);
  background-size: 14px 14px;}
.sv-monitor svg {display: block; width: 100%%; height: 58px;}
.sv-ping {transform-box: fill-box; transform-origin: center; animation: sv-ping 1.6s ease-out infinite;}
@keyframes sv-ping {from {transform: scale(1); opacity: .9;} to {transform: scale(3.4); opacity: 0;}}
.sv-nums {display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0 2px;}
.sv-nums span {background: var(--card2); border: 1px solid var(--line); border-radius: 10px; padding: 3px 8px;
  font-weight: 700; font-size: .8rem; color: var(--ink); font-variant-numeric: tabular-nums;}
.sv-nums i {font-style: normal; color: var(--muted); font-size: .62rem; font-weight: 800; margin-right: 4px; letter-spacing: .04em;}
.sv-nums u {text-decoration: none; color: var(--red);}
.sv-chip {display: inline-block; font-size: .7rem; font-weight: 700; padding: 3px 9px; margin: 4px 5px 0 0; border-radius: 999px;
  color: var(--muted); background: var(--card2); border: 1px solid var(--line);}
.sv-warn {color: var(--amber); border-color: color-mix(in srgb, var(--amber) 40%%, transparent);}
.sv-why {font-size: .8rem; color: var(--ink); margin: 8px 0 2px; padding: 9px 12px; border-radius: 14px;
  background: color-mix(in srgb, var(--c) 7%%, var(--card)); border: 1px solid color-mix(in srgb, var(--c) 22%%, transparent);}
.sv-why b {color: var(--c);} .sv-muted {color: var(--muted); font-size: .74rem;}

/* Patient page */
.sv-metricish {padding: 12px 16px; border-radius: 16px; min-height: 100%%;}
.sv-metricish small {display: block; color: var(--muted); font-size: .875rem; font-weight: 600;}
.sv-metricish b {display: block; font-size: 1.15rem; font-weight: 800; color: var(--ink); padding-top: 6px; line-height: 1.3;}
[data-testid="stMetricValue"], [data-testid="stMetricValue"] div {font-weight: 800; color: var(--ink);}
[data-testid="stMetricLabel"] p {color: var(--muted) !important; font-weight: 600;}
[data-testid="stTabs"] [role="tablist"] {gap: 4px; padding: 5px; border-radius: 16px; background: var(--card);
  border: 1px solid var(--line) !important; width: fit-content; max-width: 100%%;}
[data-testid="stTabs"] [role="tablist"]::before, [data-testid="stTabs"] [role="tablist"]::after {display: none !important;}
[data-testid="stTabs"] [role="tablist"] > :not([role="tab"]) {display: none !important;}
[data-testid="stTab"] {border-radius: 12px; padding: 8px 16px !important; border: none !important;}
[data-testid="stTab"]::before, [data-testid="stTab"]::after, [data-testid="stTab"] > div:not([data-testid]) {display: none !important;}
[data-testid="stTab"] p {font-weight: 700; color: var(--muted);}
[data-testid="stTab"][aria-selected="true"] {background: var(--ink);}
[data-testid="stTab"][aria-selected="true"] p {color: var(--bg) !important;}
[data-testid="stTabs"] > div:first-child {border-bottom: none !important; box-shadow: none !important;}
[data-testid="stDataFrame"] {border-radius: 14px; overflow: hidden;}
%(dfdark)s
.sv-login {text-align: center; margin: 9vh 0 18px; color: var(--ink);}
.sv-login .sv-ecg {width: 150px; height: 50px; color: var(--red);}
.sv-foot {text-align: center; color: var(--faint); font-size: .72rem; margin-top: 28px;}

/* ---- approved "Grey" design: board details ---- */
.sv-title, .sv-id, .sv-count, .sv-heart b {font-family: 'Sora', var(--font) !important;}
.st-key-side {display: flex; flex-direction: column;}
.st-key-side .st-key-pulse, .st-key-side [data-testid="stLayoutWrapper"]:has(.st-key-pulse),
.st-key-side [data-testid="stElementContainer"]:has(.st-key-pulse) {margin-top: auto;}
.st-key-side [data-testid="stRadioOption"] p {display: flex; align-items: center; gap: 10px;}
.st-key-side [data-testid="stRadioOption"] strong {margin-left: auto; min-width: 20px; height: 20px; border-radius: 999px; display: inline-grid;
  place-items: center; background: var(--red); color: #fff !important; font-size: .7rem;}
.st-key-bell button {position: relative; padding: 0 !important; min-height: 40px;}
.st-key-live label > div[data-testid="stWidgetLabel"] p {color: var(--green) !important; font-weight: 700;}
.sv-datepill {display: flex; align-items: center; justify-content: center; gap: 6px; height: 40px; padding: 0 14px; border-radius: 13px;
  background: var(--card); border: 1px solid var(--line); font-weight: 700; font-size: .85rem; color: var(--ink); margin-bottom: 14px;}
.st-key-riskf {margin-bottom: 14px;}
.st-key-riskf [role="group"] {background: var(--card) !important; border: 1px solid var(--line) !important; border-radius: 13px;}
.st-key-riskf [role="group"] input {background: transparent !important; color: var(--ink) !important; -webkit-text-fill-color: var(--ink);}
.st-key-riskf [role="group"] button {background: transparent !important; color: var(--muted) !important;}
[role="listbox"], [role="listbox"] * {background-color: var(--card) !important; color: var(--ink) !important;}
.st-key-riskf svg, .st-key-search [data-testid="stIconMaterial"] {color: var(--muted) !important; fill: var(--muted);}
[class*="st-key-tile-"] {padding: 18px 20px 16px; border-radius: 22px;}
[class*="st-key-tile-data-"] {border-left: 4px solid var(--amber) !important;}
[class*="st-key-tile-act-"] {border-color: color-mix(in srgb, var(--red) 30%%, transparent) !important; border-left: 4px solid var(--red) !important;}
.sv-tilehead {align-items: flex-start;}
.sv-id {font-size: 1.4rem; font-weight: 700; line-height: 1.15;}
.sv-meta {font-size: .78rem;}
.sv-heart {font-size: 1.35rem; gap: 6px;} .sv-heart b {font-weight: 700;}
.sv-monitor {padding: 6px 10px; margin: 14px 0 10px;}
.sv-monitor svg, .sv-line svg {display: block; width: 100%%;}
.sv-line {margin-top: 10px; opacity: .75;}
.sv-chips {display: flex; flex-wrap: wrap; gap: 6px; margin: 4px 0 10px;}
.sv-chips .sv-chip {margin: 0; padding: 5px 10px; border-radius: 11px; font-size: .78rem; font-weight: 800; color: var(--ink);}
.sv-chips .sv-chip i {font-style: normal; font-weight: 500; color: var(--muted); margin-right: 3px;}
.sv-chips .sv-chip.sv-hot {color: var(--red); border-color: color-mix(in srgb, var(--red) 40%%, transparent);}
.sv-why {padding: 12px 14px; font-size: .84rem; line-height: 1.5; margin: 0 0 4px;}
.sv-why .sv-ink {color: var(--ink);} .sv-why div {color: var(--muted);}
.sv-flag {color: var(--c); font-size: .84rem; font-weight: 600; margin: 0 0 6px;} .sv-flag b {color: var(--c);}
/* Stable cards: the whole card opens the patient */
[class*="st-key-tile-stable-"] {position: relative; transition: transform .15s ease;}
[class*="st-key-tile-stable-"]:hover {transform: translateY(-2px);}
[class*="st-key-tile-stable-"] [class*="st-key-open-"] {position: absolute; inset: 0; z-index: 3; margin: 0;}
[class*="st-key-tile-stable-"] [class*="st-key-open-"] button {width: 100%%; height: 100%%; opacity: 0; cursor: pointer;}

.st-key-panel-head {background: var(--card); border: 1px solid var(--line); border-radius: 22px; padding: 18px 22px !important;
  box-shadow: var(--shadow); overflow: visible !important; height: auto !important;}
.st-key-panel-head .sv-tilehead {align-items: center;}
[data-testid="stMetricValue"] > div {white-space: normal !important; overflow-wrap: anywhere;}
/* ---- v3: spacing, live charts, patient cards, locked records ---- */
[data-testid="stColumn"] > div > [data-testid="stVerticalBlock"] {gap: 14px;}
.sv-lane {margin-bottom: 0;}
[class*="st-key-tile-"] {gap: 10px; transition: box-shadow .2s ease, transform .2s ease;}
[class*="st-key-tile-"]:hover {box-shadow: 0 18px 40px -24px rgba(0,0,0,.35);}
[class*="st-key-tile-"] [data-testid="stMarkdownContainer"] p {margin-bottom: 0;}
[class*="st-key-tile-"] [data-testid="stHorizontalBlock"] {gap: 10px; margin-top: 2px;}
[class*="st-key-tile-"] button {padding-left: 8px !important; padding-right: 8px !important; white-space: nowrap;}
.sv-monitor {margin: 12px 0 10px; padding: 8px 10px;}
.sv-trends {display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px; margin-top: 6px;}
.sv-trend {background: var(--card); border: 1px solid var(--line); border-radius: 22px; padding: 18px 20px 12px; box-shadow: var(--shadow);}
.sv-trend-head {display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 6px;}
.sv-trend-head span {display: block; font-family: 'Sora', var(--font); font-weight: 700; font-size: 1rem; color: var(--ink);}
.sv-trend-head small {display: block; color: var(--muted); font-size: .74rem; margin-top: 2px;}
.sv-trend-head b {font-family: 'Sora', var(--font); font-size: 1.9rem; font-weight: 700; color: var(--ink); line-height: 1;}
.sv-trend-head i {font-style: normal; font-size: .8rem; color: var(--muted); font-weight: 600;}
.sv-trend svg text, .sv-axis text {font-family: var(--font); font-size: 11px; fill: var(--muted);}
[class*="st-key-pview-"] button, [class*="st-key-hours-"] button {border-radius: 999px !important;}
[class*="st-key-pview-"] [data-testid="stButtonGroup"], [class*="st-key-hours-"] [data-testid="stButtonGroup"] {background: var(--card);
  border: 1px solid var(--line); border-radius: 999px; padding: 4px; width: fit-content;}
[class*="st-key-pview-"] button[aria-checked="true"], [class*="st-key-hours-"] button[aria-checked="true"] {background: var(--ink) !important; color: var(--bg) !important;}
[class*="st-key-pview-"] button[aria-checked="true"] *, [class*="st-key-hours-"] button[aria-checked="true"] * {color: var(--bg) !important;}
[class*="st-key-pview-"] button, [class*="st-key-hours-"] button {border: none !important; background: transparent !important; box-shadow: none !important;}
[class*="st-key-pcard-"], [class*="st-key-plock-"] {position: relative; background: var(--card); border: 1px solid var(--line);
  border-radius: 22px; padding: 22px 22px 20px !important; box-shadow: var(--shadow); gap: 18px !important; margin-bottom: 8px; overflow: hidden;
  transition: transform .18s ease, box-shadow .18s ease, border-color .18s ease;}
[class*="st-key-pcard-"]::before {content: ""; position: absolute; left: 0; top: 0; right: 0; height: 4px; background: var(--green);}
[class*="st-key-pcard-act-"]::before {background: var(--red);}
[class*="st-key-pcard-review-"]::before, [class*="st-key-pcard-data-"]::before {background: var(--amber);}
[class*="st-key-pcard-"]:hover {transform: translateY(-2px); box-shadow: 0 22px 44px -26px rgba(0,0,0,.35);}
[class*="st-key-pcard-"] [data-testid="stMarkdownContainer"], [class*="st-key-plock-"] [data-testid="stMarkdownContainer"] {margin: 0 !important;}
[class*="st-key-pcard-"] [data-testid="stMarkdownContainer"] > div, [class*="st-key-plock-"] [data-testid="stMarkdownContainer"] > div {margin: 0;}
.sv-pc {display: flex; flex-direction: column;}
.sv-pc-top {display: flex; align-items: center; justify-content: space-between; gap: 10px; height: 32px;}
.sv-pc-top .sv-id {font-size: 1.55rem; line-height: 1; font-weight: 700; letter-spacing: -.02em; color: var(--ink);}
.sv-pc-pill {display: inline-flex; align-items: center; gap: 7px; height: 26px; padding: 0 11px; border-radius: 999px;
  font-size: .74rem; font-weight: 700; color: var(--c); background: color-mix(in srgb, var(--c) 12%%, transparent); white-space: nowrap;}
.sv-pc-pill .sv-dot {width: 7px; height: 7px; background: var(--c);}
.sv-pc .sv-meta {margin-top: 6px; height: 18px; font-size: .82rem; color: var(--muted);}
.sv-pc-live {display: flex; align-items: center; gap: 14px; height: 46px; margin-top: 16px; padding: 0 14px; border-radius: 14px; background: var(--card2);}
.sv-pc-live .sv-heart {flex: none;}
.sv-pc-spark {flex: 1; min-width: 0; height: 34px; display: flex; align-items: center;}
.sv-pc-spark .sv-line {width: 100%%;}
.sv-pc-spark .sv-monitor {margin: 0 !important; padding: 0 !important; width: 100%%; border: none; background: none;}
.sv-pc-hidden {background: repeating-linear-gradient(90deg, var(--line) 0 6px, transparent 6px 12px); height: 2px; border-radius: 2px;}
.sv-pc-conds {display: flex; gap: 6px; margin-top: 14px; height: 24px; overflow: hidden;}
.sv-chip2 {display: inline-flex; align-items: center; height: 24px; padding: 0 10px; border-radius: 999px; border: 1px solid var(--line);
  font-size: .72rem; font-weight: 600; color: var(--muted); white-space: nowrap; text-transform: capitalize;}
.sv-chip-none {border-style: dashed; text-transform: none;}
[class*="st-key-pcard-"] button, [class*="st-key-plock-"] button {height: 42px; border-radius: 12px !important; font-weight: 600;
  border: 1px solid var(--line) !important; background: var(--card) !important; color: var(--ink) !important; transition: all .15s ease;}
[class*="st-key-pcard-"] button:hover {background: var(--ink) !important; color: var(--bg) !important; border-color: var(--ink) !important;}
[class*="st-key-pcard-"] button:hover * {color: var(--bg) !important;}
[class*="st-key-plock-"] {background: var(--card);}
[class*="st-key-plock-"]::before {content: ""; position: absolute; inset: 0; pointer-events: none; opacity: .5;
  background: repeating-linear-gradient(135deg, transparent 0 12px, var(--card2) 12px 24px);}
[class*="st-key-plock-"] > * {position: relative;}
.sv-locked .sv-id, .sv-locked .sv-meta {color: var(--faint) !important;}
.sv-pill-lock {--c: var(--muted); background: var(--card2); color: var(--muted);}
[class*="st-key-plock-"] button {color: var(--muted) !important; border-style: dashed !important;}
[class*="st-key-plock-"] button:hover {border-color: var(--red) !important; color: var(--red) !important;}
[class*="st-key-plock-"] button:hover * {color: var(--red) !important;}
.sv-lockpop {text-align: center; padding: 6px 4px 10px;}
.sv-lockicon {font-size: 2.6rem; margin-bottom: 6px;}
.sv-lockpop h3 {font-family: 'Sora', var(--font); font-size: 1.25rem; margin: 0 0 6px; color: var(--ink);}
.sv-lockpop p {color: var(--muted); font-size: .9rem;}
.sv-code {margin-top: 12px; padding: 10px 12px; border-radius: 12px; background: var(--redsoft); border: 1px solid color-mix(in srgb, var(--red) 30%%, transparent);
  color: var(--ink); font-size: .82rem; line-height: 1.5;}
[data-testid="stDialog"] [role="dialog"] {background: var(--card) !important; border-radius: 22px !important;}

/* ---- alerts: one look per kind ---- */
.sv-c-page {--c: var(--red);} .sv-c-review {--c: var(--amber);} .sv-c-data {--c: #64748B;} .sv-c-done {--c: var(--green);}
[class*="st-key-al-page-"] {--c: var(--red);} [class*="st-key-al-review-"] {--c: var(--amber);}
[class*="st-key-al-data-"] {--c: #64748B;} [class*="st-key-al-done-"] {--c: var(--green);}
[class*="st-key-al-"] {position: relative; background: var(--card); border: 1px solid var(--line); border-radius: 18px;
  padding: 18px 20px 18px 24px !important; margin-bottom: 4px; box-shadow: var(--shadow); overflow: hidden;}
[class*="st-key-al-"]::before {content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 5px; background: var(--c);}
[class*="st-key-al-page-"] {background: color-mix(in srgb, var(--red) 7%%, var(--card)); border-color: color-mix(in srgb, var(--red) 28%%, transparent);}
[class*="st-key-al-review-"] {border-color: color-mix(in srgb, var(--amber) 30%%, transparent);}
[class*="st-key-al-data-"] {border-style: dashed; border-color: color-mix(in srgb, #64748B 45%%, transparent); box-shadow: none;}
[class*="st-key-al-done-"] {opacity: .62; box-shadow: none;}
[class*="st-key-al-done-"]::before {width: 3px;}
.sv-al {display: flex; gap: 16px; align-items: flex-start;}
.sv-al-ico {flex: none; width: 42px; height: 42px; border-radius: 12px; display: grid; place-items: center;
  background: color-mix(in srgb, var(--c) 14%%, transparent); color: var(--c);}
.sv-al-ico svg {width: 22px; height: 22px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round;}
[class*="st-key-al-page-"] .sv-al-ico {background: var(--red); color: #fff; animation: sv-ring 1.6s ease-out infinite;}
.sv-al-body {flex: 1; min-width: 0;}
.sv-al-top {display: flex; align-items: center; flex-wrap: wrap; gap: 10px;}
.sv-al-pill {font-size: .68rem; font-weight: 800; letter-spacing: .06em; text-transform: uppercase; color: var(--c);
  background: color-mix(in srgb, var(--c) 13%%, transparent); padding: 4px 9px; border-radius: 999px;}
.sv-al-pid {font-family: 'Sora', var(--font); font-size: 1.2rem; color: var(--ink);}
.sv-al-time {font-size: .8rem; color: var(--muted);}
.sv-atag {font-size: .72rem; color: var(--muted); border: 1px solid var(--line); border-radius: 999px; padding: 2px 8px;}
.sv-al-vit {display: flex; flex-wrap: wrap; gap: 6px; margin-top: 12px;}
.sv-av {display: inline-flex; align-items: baseline; gap: 5px; padding: 5px 10px; border-radius: 10px; background: var(--card2);
  font-weight: 700; font-size: .9rem; color: var(--ink);}
.sv-av i {font-style: normal; font-weight: 600; font-size: .72rem; color: var(--muted);}
.sv-av small {font-size: .7rem; color: var(--muted); font-weight: 500;}
.sv-av.hot {background: color-mix(in srgb, var(--c) 14%%, transparent); color: var(--c);}
.sv-al-why {margin-top: 10px; font-size: .84rem; line-height: 1.5; color: var(--ink);}
.sv-al-meta {margin-top: 8px; font-size: .75rem; color: var(--muted);}
[class*="st-key-al-review-"] button, [class*="st-key-al-data-"] button {border-radius: 12px !important; height: 42px;}
[class*="st-key-al-page-"] button {border-radius: 12px !important; height: 42px; font-weight: 700;}
.sv-asum {display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin: 4px 0 18px;}
.sv-asum-c {display: flex; gap: 14px; align-items: center; background: var(--card); border: 1px solid var(--line); border-radius: 18px;
  padding: 16px 18px; box-shadow: var(--shadow); border-top: 4px solid var(--c);}
.sv-asum-c b {display: block; font-family: 'Sora', var(--font); font-size: 1.7rem; line-height: 1; color: var(--ink);}
.sv-asum-c span:not(.sv-al-ico) {display: block; font-weight: 700; font-size: .9rem; color: var(--ink); margin-top: 4px;}
.sv-asum-c small {display: block; font-size: .74rem; color: var(--muted);}
.sv-asec {display: flex; align-items: center; gap: 10px; margin: 18px 0 4px; font-family: 'Sora', var(--font); font-weight: 700;
  font-size: 1.05rem; color: var(--ink);}
.sv-asec .sv-dot {width: 10px; height: 10px; background: var(--c);}
.sv-asec i {font-style: normal; font-size: .75rem; font-weight: 700; color: var(--c); background: color-mix(in srgb, var(--c) 13%%, transparent);
  padding: 2px 9px; border-radius: 999px;}
.st-key-afilter [data-testid="stButtonGroup"] {background: var(--card); border: 1px solid var(--line); border-radius: 999px; padding: 4px; width: fit-content;}
.st-key-afilter button {border: none !important; background: transparent !important; border-radius: 999px !important; box-shadow: none !important;}
.st-key-afilter button[aria-checked="true"] {background: var(--ink) !important;}
.st-key-afilter button[aria-checked="true"] * {color: var(--bg) !important;}

/* ---- layout v4: one spacing rhythm, fixed sidebar ---- */
[data-testid="stMarkdownContainer"] {margin-bottom: 0 !important;}
[data-testid="stMarkdownContainer"] > p:last-child {margin-bottom: 0;}
[data-testid="stMain"] [data-testid="stVerticalBlock"] {gap: 16px;}
[class*="st-key-tile-"], [class*="st-key-pcard-"], [class*="st-key-plock-"], [class*="st-key-al-"] {gap: 12px !important;}
.sv-lane {margin: 0 !important;}
.sv-empty {margin: 0 !important;}
.sv-asec {margin: 10px 0 0 !important;}
.sv-asum {margin: 0 !important;}
[data-testid="stColumn"]:has(.st-key-side) {flex: 0 0 236px !important; width: 236px !important; min-width: 236px !important;}
[data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-side) {flex-wrap: nowrap !important; gap: 24px !important;}
[data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-side) > [data-testid="stColumn"]:not(:has(.st-key-side)) {
  flex: 1 1 0 !important; width: auto !important; min-width: 0 !important;}
.st-key-side {position: fixed !important; top: 16px !important; bottom: 16px; width: 236px !important; min-height: 0 !important;
  overflow-y: auto; z-index: 60;}
.st-key-side::-webkit-scrollbar {width: 0;}

/* ---- records ---- */
.st-key-recopen [role="group"] {background: var(--card) !important; border: 1px solid var(--line) !important; border-radius: 13px;}
.st-key-recopen [role="group"] input {background: transparent !important; color: var(--ink) !important; -webkit-text-fill-color: var(--ink);}
.st-key-recopen [role="group"] button {background: transparent !important; color: var(--muted) !important;}
.st-key-recview [data-testid="stButtonGroup"] {background: var(--card); border: 1px solid var(--line); border-radius: 999px; padding: 4px; width: fit-content;}
.st-key-recview button {border: none !important; background: transparent !important; border-radius: 999px !important; box-shadow: none !important;}
.st-key-recview button[aria-checked="true"] {background: var(--ink) !important;}
.st-key-recview button[aria-checked="true"] * {color: var(--bg) !important;}
.sv-rec-wrap {background: var(--card); border: 1px solid var(--line); border-radius: 22px; box-shadow: var(--shadow); overflow-x: auto;}
.sv-rec {width: 100%%; border-collapse: separate; border-spacing: 0; min-width: 980px;}
.sv-rec thead th {position: sticky; top: 0; background: var(--card); text-align: left; font-size: .74rem; font-weight: 700;
  letter-spacing: .06em; text-transform: uppercase; color: var(--muted); padding: 16px 16px 12px; border-bottom: 1px solid var(--line);}
.sv-rec thead th small {display: inline-block; margin-left: 6px; font-size: .62rem; letter-spacing: 0; text-transform: none;
  color: var(--amber); background: color-mix(in srgb, var(--amber) 13%%, transparent); padding: 1px 6px; border-radius: 999px;}
.sv-rec tbody tr + tr > * {border-top: 1px solid var(--line);}
.sv-rec tbody tr:hover > * {background: color-mix(in srgb, var(--ink) 2.5%%, var(--card));}
.sv-rec tbody th.sv-rp {text-align: left; padding: 16px 18px; min-width: 150px; vertical-align: middle; border-left: 4px solid var(--c);}
.sv-rp b {display: block; font-family: 'Sora', var(--font); font-size: 1.15rem; color: var(--ink);}
.sv-rp small {display: block; color: var(--muted); font-size: .76rem; margin: 2px 0 8px; font-weight: 500;}
.sv-rp .sv-pc-pill {height: 22px; font-size: .68rem;}
.sv-rc {padding: 12px; vertical-align: top; min-width: 132px;}
.sv-rc > * {position: relative;}
.sv-rc-crit {box-shadow: inset 0 3px 0 var(--red);} .sv-rc-warn {box-shadow: inset 0 3px 0 var(--amber);}
.sv-rc-none span {display: block; text-align: center; color: var(--faint); font-size: .8rem; padding: 18px 0;}
.sv-rc-grid {display: grid; grid-template-columns: 1fr 1fr; gap: 6px 10px;}
.sv-rc-grid div {display: flex; flex-direction: column;}
.sv-rc-grid i {font-style: normal; font-size: .64rem; font-weight: 700; color: var(--muted); letter-spacing: .04em; text-transform: uppercase;}
.sv-rc-grid b {font-size: .95rem; color: var(--ink); line-height: 1.2;}
.sv-rc-grid small {display: none;}
.sv-rc-bar {display: flex; height: 5px; border-radius: 99px; overflow: hidden; margin-top: 10px; background: var(--card2);}
.sv-rc-foot {display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-top: 8px; font-size: .68rem; color: var(--muted);}
.sv-rc-al {font-weight: 700; color: var(--red); background: color-mix(in srgb, var(--red) 11%%, transparent); padding: 1px 7px; border-radius: 999px;}
.sv-rc-main b {font-family: 'Sora', var(--font); font-size: 1.45rem; color: var(--ink);}
.sv-rc-main em {font-style: normal; color: var(--faint); margin: 0 1px;}
.sv-rc-main small {margin-left: 4px; font-size: .7rem; color: var(--muted);}
.sv-rc-rng {font-size: .76rem; color: var(--muted); margin-top: 2px;}
.sv-rec-key {display: flex; flex-wrap: wrap; gap: 8px 20px; margin-top: 12px; font-size: .76rem; color: var(--muted);}
.sv-rec-key i {display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 6px; vertical-align: -1px;}

@media (prefers-reduced-motion: reduce) {.stApp, .stApp * {animation: none !important; transition: none !important;}}
</style>"""
# The data table is drawn on a canvas that only knows Streamlit's light theme, so in dark mode it is inverted.
st.markdown(CSS % dict(T, dfdark='[data-testid="stDataFrame"] {filter: invert(.92) hue-rotate(180deg);}' if DARK else ""),
            unsafe_allow_html=True)


@st.cache_resource
def _http() -> requests.Session:
    """One keep-alive connection pool for every API call, so no request pays for a new TCP connection."""
    return requests.Session()


class _Resp:
    """A stored API answer: the status code and the JSON body."""
    def __init__(self, status_code: int, body):
        self.status_code, self._body = status_code, body

    def json(self):
        return self._body


_MEMO: dict = {}       # GET answers for the current screen only, so the same data is never fetched twice per render


def api(method: str, path: str, **kw):
    key = (method, path, repr(sorted((kw.get("params") or {}).items())))
    if method == "GET" and key in _MEMO:
        return _MEMO[key]
    headers = {"Authorization": f"Bearer {st.session_state.get('token', '')}"}
    try:
        try:
            r = _http().request(method, API + path, headers=headers, timeout=10, **kw)
        except requests.ConnectionError:
            # A pooled keep-alive connection the server had just closed: try once more on a fresh one.
            r = _http().request(method, API + path, headers=headers, timeout=10, **kw)
    except requests.RequestException as e:
        print(f"API unreachable: {method} {path}: {e!r}", file=sys.stderr, flush=True)
        # Tell the truth: never show old numbers as if they were live.
        st.error("⚠️ Cannot reach the Smart Vitals API. Nothing on this screen is live. "
                 "Patients are still monitored by their phones; call the on-call team if this lasts.")
        st.stop()
    if r.status_code == 401 and "token" in st.session_state:
        st.session_state.clear()
        st.rerun()
    try:
        body = r.json()
    except ValueError:
        body = None
    out = _Resp(r.status_code, body)
    if method == "GET":
        _MEMO[key] = out
    else:
        _MEMO.clear()      # a change was made: read everything fresh
    return out


def pill(status: str) -> str:
    return f'<span class="sv-tag" style="--c:{TONE.get(status, GREY)}">{status.upper()}</span>'


def heart(hr, colour: str | None = None) -> str:
    """A heart that beats at the patient's real, latest heart rate. No reading, no beat."""
    svg = f'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="{HEART_PATH}"/></svg>'
    if hr is None:
        return f'<span class="sv-heart sv-still">{svg}<b>––</b><i>bpm</i></span>'
    c = f"--c:{colour};" if colour else ""
    return (f'<span class="sv-heart" style="{c}--beat:{60 / max(hr, 20):.2f}s" title="Beats at the latest heart rate">'
            f'{svg}<b>{hr:g}</b><i>bpm</i></span>')


def smooth(points: list) -> str:
    """A soft curve through the points (Catmull-Rom turned into cubic Beziers): it passes through every real
    reading, it only rounds the corners between them."""
    if len(points) == 1:
        x, y = points[0]
        return f"M{x:.1f} {y:.1f}"
    d = [f"M{points[0][0]:.1f} {points[0][1]:.1f}"]
    for i in range(len(points) - 1):
        p0 = points[i - 1] if i else points[i]
        p1, p2 = points[i], points[i + 1]
        p3 = points[i + 2] if i + 2 < len(points) else p2
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        d.append(f"C{c1[0]:.1f} {c1[1]:.1f} {c2[0]:.1f} {c2[1]:.1f} {p2[0]:.1f} {p2[1]:.1f}")
    return " ".join(d)


def runs(xy: list) -> list:
    """Split (x, y-or-None) pairs into unbroken runs: a gap in the data is a gap in the line, never joined."""
    out, cur = [], []
    for x, y in xy:
        if y is None:
            if cur:
                out.append(cur)
            cur = []
        else:
            cur.append((x, y))
    if cur:
        out.append(cur)
    return out


_GID = [0]


def line_svg(xy: list, colour: str, w: int, h: int, area: bool = True, dot: bool = True, stroke: float = 2.2) -> str:
    """Smooth line with a soft gradient underneath and a pulsing dot on the newest point."""
    _GID[0] += 1
    gid = f"g{_GID[0]}"
    out = (f'<defs><linearGradient id="{gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{colour}" '
           f'stop-opacity=".22"/><stop offset="1" stop-color="{colour}" stop-opacity="0"/></linearGradient></defs>')
    last = None
    for run in runs(xy):
        path = smooth(run)
        if area and len(run) > 1:
            out += f'<path d="{path} L{run[-1][0]:.1f} {h} L{run[0][0]:.1f} {h} Z" fill="url(#{gid})" stroke="none"/>'
        out += (f'<path d="{path}" fill="none" stroke="{colour}" stroke-width="{stroke}" stroke-linecap="round" '
                f'stroke-linejoin="round"/>')
        last = run[-1]
    if dot and last:
        x, y = last
        out += (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.4" fill="{colour}"/><circle class="sv-ping" cx="{x:.1f}" '
                f'cy="{y:.1f}" r="3.4" fill="none" stroke="{colour}" stroke-width="1.4"/>')
    return out


def monitor(strip: list, colour: str, height: int = 64, boxed: bool = True, w: int = 320) -> str:
    """The patient's real heart rate over the last 60 minutes, drawn like a small bedside monitor. The line breaks
    where nothing arrived, it is a flat dashed line when nothing arrived at all, and the newest point pulses only if
    it is less than three minutes old. Nothing is invented."""
    n = max(len(strip), 1)
    vals = [None if s is None else s.get("hr") for s in strip]
    seen = [v for v in vals if v is not None]
    if not seen:
        svg = f'<path d="M0 {height / 2} H{w}" stroke="{colour}" stroke-width="2" stroke-dasharray="5 7" fill="none"/>'
    else:
        lo, hi = min(seen) - 4, max(seen) + 4
        xy = [(6 + i * (w - 12) / max(n - 1, 1), None if v is None else height - 6 - (v - lo) / (hi - lo) * (height - 12))
              for i, v in enumerate(vals)]
        fresh = vals[-3:] != [None, None, None]
        svg = line_svg(xy, colour, w, height, area=boxed, dot=fresh)
    pic = (f'<svg viewBox="0 0 {w} {height}" style="width:100%;height:auto;display:block" role="img" '
           f'aria-label="Heart rate over the last hour">{svg}</svg>')
    return f'<div class="sv-monitor">{pic}</div>' if boxed else f'<div class="sv-line">{pic}</div>'


def trend_card(df: pd.DataFrame, vital: str, limits: dict, alerts: list, start, end) -> str:
    """One vital as a clean live chart: the latest value large, a smooth line of the real readings with a soft
    fill, this patient's Critical (red) and Warning (amber) limits as dashed lines, alerts marked, gaps left open."""
    name, unit = VITALS[vital]
    d = df[["sensor_time", vital]].dropna()
    w, h, pad_l, pad_b, pad_t = 640, 230, 46, 26, 14
    if d.empty:
        return (f'<div class="sv-trend"><div class="sv-trend-head"><span>{name}</span><b>––</b></div>'
                f'<div class="sv-empty">No {name} readings in this window.</div></div>')
    span = (end - start).total_seconds()
    # at most ~300 points: one per time bucket (the mean), empty buckets stay empty so gaps stay visible
    buckets = 300
    d = d.assign(b=((d["sensor_time"] - start).dt.total_seconds() / span * buckets).clip(0, buckets - 1).astype(int))
    g = d.groupby("b")[vital].mean()
    gap = max(2, int(buckets * 600 / span))           # 10 minutes with nothing = a gap
    vals = list(g.values)
    lim = limits.get(vital, {})
    lines = [(lim.get("crit_low"), RED), (lim.get("crit_high"), RED), (lim.get("warn_low"), AMBER), (lim.get("warn_high"), AMBER)]
    lo, hi = min(vals), max(vals)
    for v, _ in lines:                                 # show a limit when it is near the data
        if v is not None and lo - (hi - lo + 4) * 0.6 <= v <= hi + (hi - lo + 4) * 0.6:
            lo, hi = min(lo, v), max(hi, v)
    padv = (hi - lo) * 0.12 or 2
    lo, hi = lo - padv, hi + padv
    X = lambda b: pad_l + b / (buckets - 1) * (w - pad_l - 8)          # noqa: E731
    Y = lambda v: pad_t + (hi - v) / (hi - lo) * (h - pad_t - pad_b)   # noqa: E731
    xy, prev = [], None
    for b, v in g.items():
        if prev is not None and b - prev > gap:
            xy.append((X(prev), None))
        xy.append((X(b), Y(v)))
        prev = b
    grid = "".join(f'<line x1="{pad_l}" x2="{w - 8}" y1="{Y(lo + (hi - lo) * k / 3):.1f}" y2="{Y(lo + (hi - lo) * k / 3):.1f}" '
                   f'stroke="{GRID}" stroke-width="1"/>' for k in range(4))
    ylab = "".join(f'<text x="{pad_l - 8}" y="{Y(lo + (hi - lo) * k / 3) + 4:.1f}" text-anchor="end">{lo + (hi - lo) * k / 3:.0f}</text>'
                   for k in range(4))
    fmt = "%H:%M" if span <= 86400 else "%a %H:%M"
    xlab = "".join(f'<text x="{pad_l + k * (w - pad_l - 8) / 3:.1f}" y="{h - 6}" text-anchor="{a}">'
                   f'{(start + (end - start) * k / 3).strftime(fmt)}</text>'
                   for k, a in ((0, "start"), (1, "middle"), (2, "middle"), (3, "end")))
    lim_svg = "".join(f'<line x1="{pad_l}" x2="{w - 8}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="{c}" stroke-width="1.3" '
                      f'stroke-dasharray="5 5"/><text x="{w - 10}" y="{Y(v) - 5:.1f}" text-anchor="end" fill="{c}">{v:g}</text>'
                      for v, c in lines if v is not None and lo <= v <= hi)
    marks = ""
    for a in alerts:
        if a["kind"] != "clinical" or not a["first_sensor_time"]:
            continue
        t = pd.to_datetime(a["first_sensor_time"])
        if not (start <= t <= end):
            continue
        x = X((t - start).total_seconds() / span * (buckets - 1))
        c = RED if a["level"] == "page" else AMBER
        marks += f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{pad_t}" y2="{h - pad_b}" stroke="{c}" stroke-width="1" opacity=".5"/>' \
                 f'<path d="M{x - 6:.1f} {pad_t - 2} L{x + 6:.1f} {pad_t - 2} L{x:.1f} {pad_t + 8}" fill="{c}"/>'
    latest = d[vital].iloc[-1]
    colour = INK
    svg = (f'<svg viewBox="0 0 {w} {h}" style="width:100%;height:auto;display:block" role="img" '
           f'aria-label="{name} over time">{grid}{lim_svg}{marks}{line_svg(xy, colour, w, h - pad_b)}'
           f'<g class="sv-axis">{ylab}{xlab}</g></svg>')
    stats = f'min {d[vital].min():g} · avg {d[vital].mean():.1f} · max {d[vital].max():g}'
    return (f'<div class="sv-trend"><div class="sv-trend-head"><div><span>{name}</span><small>{stats}</small></div>'
            f'<b>{latest:g}<i> {unit}</i></b></div>{svg}</div>')


def hhmm(iso: str | None) -> str:
    return iso[11:16] if iso else "–"


def hero(title: str, sub: str, mark: bool = True) -> str:
    return (f'<div class="sv-hero">{ECG if mark else ""}<div><div class="sv-title">{title}</div>'
            f'<div class="sv-sub"><span class="sv-live"></span>{sub}</div></div></div>')


def lane_head(name: str, colour: str, hint: str, n: int) -> str:
    hot = " sv-hot" if n and colour == RED else ""
    return (f'<div class="sv-lane" style="--c:{colour}"><span class="sv-dot{hot}"></span><div><b>{name}</b>'
            f'<small>{hint}</small></div><span class="sv-count">{n}</span></div>')


def login_page():
    left, mid, right = st.columns([1, 1.1, 1])
    with mid:
        st.markdown(f'<div class="sv-login">{ECG}<div class="sv-title">Smart Vitals</div><div class="sv-sub">'
                    'Remote patient monitoring for MedLink Community Health Trust<br>'
                    'Simulated patients only · educational prototype, not a medical device</div></div>',
                    unsafe_allow_html=True)
        with st.form("login"):
            user = st.text_input("Username")
            pw = st.text_input("Password", type="password")
            if st.form_submit_button("Log in", type="primary", width="stretch"):
                try:
                    r = requests.post(API + "/auth/login", json={"username": user, "password": pw}, timeout=10)
                except requests.RequestException:
                    st.error("⚠️ Cannot reach the Smart Vitals API.")
                    st.stop()
                if r.status_code < 400:
                    st.session_state.update(token=r.json()["access_token"], user=r.json()["username"], role=r.json()["role"])
                    st.rerun()
                st.error("Wrong username or password")


def sidebar(patients: list, alerts: list) -> str:
    """The left menu, as in the design: brand, pages (Alerts shows how many are open), and the ward pulse."""
    role = st.session_state["role"]
    pages = ["Triage board", "Patients", "Records", "Alerts"] + (["Audit"] if role == "admin" else [])
    icons = {"Triage board": ":material/grid_view:", "Patients": ":material/group:", "Alerts": ":material/notifications:",
             "Records": ":material/table_chart:", "Audit": ":material/history:"}
    n = len(alerts)
    with st.container(key="side"):
        st.markdown(f'<div class="sv-brand">{LOGO}<span>Smart Vitals</span></div>', unsafe_allow_html=True)
        page = st.radio("Menu", pages, key="nav", label_visibility="collapsed", width="stretch",
                        format_func=lambda p: f"{icons[p]} {p}" + (f" **{n}**" if p == "Alerts" and n else ""),
                        on_change=lambda: st.session_state.pop("patient", None))
        sending = sum(1 for p in patients if p["status"] != "No data")
        with st.container(key="pulse"):
            st.markdown(f'<div class="sv-pulse"><small>WARD PULSE</small>{ECG}<span>{len(patients)} patients · '
                        f'{sending} sending</span></div><div class="sv-disc">Simulated patients only. Educational '
                        'prototype, not a medical device.</div>', unsafe_allow_html=True)
    return page


def go_alerts():
    st.session_state["nav"] = "Alerts"
    st.session_state.pop("patient", None)


def topbar(alerts: list, refresh: int) -> bool:
    """As in the design: search, live, alerts bell, light/dark, who is logged in, log out."""
    role, user = st.session_state["role"], st.session_state["user"]
    with st.container(key="topbar"):
        c = st.columns([4.0, 1.85, 0.6, 0.95, 1.5, 1.05], vertical_alignment="center")
        c[0].text_input("Search", key="search", placeholder="Search patients", icon=":material/search:")
        live = c[1].toggle(f"Live · every {refresh} s", value=True, key="live", help="Turn off while you fill in a form.")
        c[2].button(str(len(alerts)), key="bell", icon=":material/notifications:", on_click=go_alerts,
                    help="Open alerts", width="stretch")
        with c[3]:
            st.segmented_control("Theme", ["Light", "Dark"], default="Light", key="theme", label_visibility="collapsed",
                                 format_func=lambda t: ":material/light_mode:" if t == "Light" else ":material/dark_mode:")
        initials = "".join(w[0] for w in user.replace(".", " ").split()[:2]).upper()
        name = user.replace("dr.", "Dr ").title() if user.startswith("dr.") else user
        c[4].markdown(f'<div class="sv-user"><span class="sv-avatar">{initials}</span><span><b>{name}</b>'
                      f'<small>{role.title()}</small></span></div>', unsafe_allow_html=True)
        if c[5].button("Log out", key="logout", icon=":material/logout:", width="stretch"):
            st.session_state.clear()
            st.rerun()
    return live


def short_why(reasons: list) -> str:
    """The first reason without its working-out, plus how many more there are."""
    if not reasons:
        return ""
    more = len(reasons) - 1
    return reasons[0].split(" (")[0] + (f" (+{more} more)" if more > 0 else "")


ICONS = {   # small line icons, one per kind of alert
    "page": '<path d="M12 3 2 20h20L12 3z"/><path d="M12 10v4"/><circle cx="12" cy="17" r=".6"/>',
    "review": '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "data": '<path d="M2 8.8a15 15 0 0 1 20 0"/><path d="M5.5 12.5a10 10 0 0 1 13 0"/><path d="M9 16a5 5 0 0 1 6 0"/>'
            '<path d="M3 3l18 18"/>',
    "done": '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
}
CATS = {   # name on the card, colour, the button
    "page": ("Critical · page", None, "Acknowledge"),
    "review": ("Review", None, "Mark as seen"),
    "data": ("Data problem", None, "Mark as seen"),
    "done": ("Handled", None, None),
}


def alert_cat(a: dict) -> str:
    if a["state"] != "open":
        return "done"
    if a["kind"] == "sensor":
        return "data"
    return "review" if a["level"] == "review" else "page"


def alert_card(a: dict, key: str):
    """One alert. Each kind looks different at a glance: critical (red, filled), review (amber), data problem
    (grey, dashed, sensor icon), handled (faded, with a tick)."""
    cat = alert_cat(a)
    label, _, action = CATS[cat]
    v = a["vitals"] or {}
    why = "; ".join(a["reasons"]) if a["reasons"] else ""
    vit = "".join(f'<span class="sv-av{" hot" if VITALS[k][0].split()[0] in why else ""}"><i>{SHORT[k]}</i>{v[k]:g}'
                  f'<small>{VITALS[k][1]}</small></span>' for k in VITALS if v.get(k) is not None)
    tags = ("<span class='sv-atag'>⏫ escalated to on-call</span>" if a["escalated_at"] else "") + \
           ("<span class='sv-atag'>📱 raised on the phone offline</span>" if a["seen_on_phone"] else "")
    meta = f"{a['readings']} reading(s)"
    if a["confidence"] is not None:
        meta += f" · model {a['confidence']:.0%} sure"
    meta += " · ended" if a["ended_at"] else " · ongoing"
    if cat == "done":
        meta = f"✓ {a['acknowledged_by']} at {hhmm(a['acknowledged_at'])} UTC · " + meta
    with st.container(key=f"al-{cat}-{key}-{a['id']}"):
        c = st.columns([5, 1.35] if action else [1], vertical_alignment="center", gap="medium")
        c[0].markdown(
            f'<div class="sv-al"><span class="sv-al-ico"><svg viewBox="0 0 24 24">{ICONS[cat]}</svg></span>'
            f'<div class="sv-al-body"><div class="sv-al-top"><span class="sv-al-pill">{label}</span>'
            f'<b class="sv-al-pid">{a["patient_id"]}</b><span class="sv-al-time">since {hhmm(a["first_sensor_time"])} UTC</span>{tags}</div>'
            + (f'<div class="sv-al-vit">{vit}</div>' if vit else "")
            + (f'<div class="sv-al-why">{why}</div>' if why else "")
            + f'<div class="sv-al-meta">{meta}</div></div></div>', unsafe_allow_html=True)
        if action and c[1].button(action, key=f"ack-{key}-{a['id']}", width="stretch",
                                  type="primary" if cat == "page" else "secondary"):
            api("POST", f"/alerts/{a['id']}/ack")
            st.rerun()


def quality_chips(p: dict) -> str:
    chips = "".join(f'<span class="sv-chip sv-warn">⚠ {f}</span>' for f in p["data_quality"]["flags"])
    if p["personal_limits"]:
        chips += '<span class="sv-chip">own limits: ' + ", ".join(SHORT[v] for v in p["personal_limits"]) + "</span>"
    if p["spo2_scale"] == 2:
        chips += '<span class="sv-chip">SpO2 scale 2 (88–92%)</span>'
    return chips

def lane_of(p: dict, alerts: list) -> str:
    """Which lane a patient sits in. The most urgent reason wins."""
    mine = [a for a in alerts if a["patient_id"] == p["id"]]
    if p["status"] == "Critical" or any(a["kind"] == "clinical" and a["level"] == "page" for a in mine):
        return "act"
    if p["status"] == "Warning" or any(a["kind"] == "clinical" and a["level"] == "review" for a in mine):
        return "review"
    if p["status"] == "No data" or p["data_quality"]["flags"] or any(a["kind"] == "sensor" for a in mine):
        return "data"
    return "stable"


def chips(live: dict | None, reasons: str, unwell: bool) -> str:
    """Three numbers, as in the design. A number turns red when the alert's reasons mention it."""
    if not live:
        return ""
    def one(label, key, text):
        hot = " sv-hot" if unwell and label.split()[0] in reasons else ""
        return f'<span class="sv-chip{hot}"><i>{label}</i> {text}</span>'
    bp = (f'{live["systolic_bp"]:g}/{live["diastolic_bp"]:g}' if live.get("systolic_bp") is not None
          and live.get("diastolic_bp") is not None else "––")
    out = [one("SpO2", "spo2", "––" if live.get("spo2") is None else f'{live["spo2"]:g}%'), one("BP", "systolic_bp", bp),
           one("Temp", "temperature", "––" if live.get("temperature") is None else f'{live["temperature"]:g}°')]
    return '<div class="sv-chips">' + "".join(out) + "</div>"


def tile(p: dict, alerts: list, lane: str):
    """One patient on the board, kept short: who, heart rate, the last hour, three numbers and a one-line summary.
    The full description (all reasons, vitals at the alert, confidence) is on the patient page, behind Open."""
    mine = [a for a in alerts if a["patient_id"] == p["id"]]
    todo = sorted(mine, key=lambda a: (a["kind"] != "clinical", a["level"] != "page"))
    r = p["last_reading"]
    live = r if r and p["status"] != "No data" else None        # an out-of-date reading never looks live
    colour = dict((k, c) for k, _, c, _ in LANES)[lane]
    conds = ", ".join(p["conditions"])
    meta = f'{p["age"]} y' + (f" · {conds}" if conds and lane != "stable" else "") + f' · {p["risk_group"]} risk'
    if p["status"] == "No data":
        mins = p["data_quality"].get("minutes_since_last")
        meta += " · NO DATA" + (f" for {mins} min" if mins else "")
    head = (f'<div class="sv-tilehead"><div><div class="sv-id">{p["id"]}</div><div class="sv-meta">{meta}</div></div>'
            f'{heart(live.get("heart_rate") if live else None, colour)}</div>')
    with st.container(key=f"tile-{lane}-{p['id']}"):
        if lane == "stable":
            st.markdown(head + monitor(p["strip"], colour, 30, boxed=False), unsafe_allow_html=True)
            st.button("Open", key=f"open-{p['id']}", on_click=st.session_state.__setitem__, args=("patient", p["id"]))
            return
        a = todo[0] if todo else None
        reasons = "; ".join(a["reasons"]) if a else ""
        html = head + monitor(p["strip"], colour if live else colour, 54) + chips(live, reasons, p["status"] in ("Critical", "Warning"))
        if a and a["kind"] == "clinical":
            label = "PAGE" if a["level"] == "page" else "REVIEW"
            html += (f'<div class="sv-why" style="--c:{colour}"><b>⚠ {label} · {p["id"]} at {hhmm(a["first_sensor_time"])}</b>'
                     f'<div><b class="sv-ink">Why:</b> {short_why(a["reasons"]) or "–"}</div></div>')
        elif a:
            html += (f'<div class="sv-flag" style="--c:{colour}">◌ <b>CHECK DATA · {p["id"]}</b> · '
                     f'{short_why(a["reasons"]) or "check the sensor"}</div>')
        elif p["data_quality"]["flags"]:
            html += f'<div class="sv-flag" style="--c:{colour}">◌ {p["data_quality"]["flags"][0]}</div>'
        st.markdown(html, unsafe_allow_html=True)
        buttons = st.columns([2, 3]) if a else [st.container()]
        buttons[0].button("Open", key=f"open-{p['id']}", icon=":material/visibility:", width="stretch",
                          on_click=st.session_state.__setitem__, args=("patient", p["id"]))
        if a:
            paged = a["kind"] == "clinical" and a["level"] == "page"
            if buttons[1].button("Acknowledge" if paged else "Mark as seen", key=f"ack-{a['id']}", width="stretch",
                                 type="primary" if paged else "secondary"):
                api("POST", f"/alerts/{a['id']}/ack")
                st.rerun()


def home_page(meta: dict):
    """The triage board, as in the design: every patient sits in exactly one lane, most urgent on the left."""
    role = st.session_state["role"]
    data = api("GET", "/board").json()
    patients, alerts = data["patients"], data["alerts"]
    find = st.session_state.get("search", "").strip().lower()
    if find:
        patients = [p for p in patients if find in p["id"].lower() or any(find in c.lower() for c in p["conditions"])]
    who = {"clinician": "My patients", "oncall": "Escalated to on-call", "admin": "All patients"}[role]
    c = st.columns([4, 1.2, 1.3], vertical_alignment="bottom")
    c[0].markdown(hero("Triage board", f"{who} · data up to {hhmm(meta['feed_time'])} UTC · refreshes every "
                                       f"{meta['refresh_seconds']} s" + (f" · matches for “{find}”" if find else "")),
                  unsafe_allow_html=True)
    group = c[1].selectbox("Risk group", ["All risk groups", "High", "Medium", "Low"], key="riskf",
                           label_visibility="collapsed")
    if group != "All risk groups":
        patients = [p for p in patients if p["risk_group"] == group]
    feed = pd.to_datetime(meta["feed_time"]) if meta.get("feed_time") else None
    c[2].markdown(f'<div class="sv-datepill">🕒 {feed.strftime("%a %d %b · %H:%M") if feed is not None else "–"}</div>',
                  unsafe_allow_html=True)
    lanes = {key: [p for p in patients if lane_of(p, alerts) == key] for key, *_ in LANES}
    empty = {"act": "No pages waiting.", "review": "Nothing to review.", "data": "All phones are sending good data.",
             "stable": "No patients here."}
    shown = [ln for ln in LANES if ln[0] != "review" or lanes["review"]]   # Review appears only when it has someone
    for col, (key, name, colour, hint) in zip(st.columns(len(shown), gap="medium"), shown):
        with col:
            st.markdown(lane_head(name, colour, hint, len(lanes[key])), unsafe_allow_html=True)
            for p in lanes[key]:
                tile(p, alerts, key)
            if not lanes[key]:
                st.markdown(f'<div class="sv-empty">{empty[key]}</div>', unsafe_allow_html=True)


@st.dialog("Access refused")
def locked_dialog(pid: str, code: int, detail: str):
    st.markdown(f'<div class="sv-lockpop"><div class="sv-lockicon">🔒</div><h3>{pid} is not assigned to you</h3>'
                f'<p>Only the patient\'s own clinician (or an admin) can open this record.</p>'
                f'<div class="sv-code">Server answered <b>{code}</b> · “{detail}”<br>This attempt was recorded in the audit log.</div>'
                '</div>', unsafe_allow_html=True)
    if st.button("OK", type="primary", width="stretch", key="lock-ok"):
        st.rerun()


def try_open(pid: str):
    """Ask the API, never just the screen: the server decides who may open a record."""
    r = api("GET", f"/patients/{pid}")
    if r.status_code == 200:
        st.session_state["patient"] = pid
        st.rerun()
    detail = (r.json() or {}).get("detail", "Forbidden") if isinstance(r.json(), dict) else "Forbidden"
    locked_dialog(pid, r.status_code, detail)


def patients_page(meta: dict):
    """Every patient as a card. Yours open; other clinicians' patients are shown locked (security, R5)."""
    data = api("GET", "/board").json()
    patients, alerts = data["patients"], data["alerts"]
    directory = api("GET", "/directory").json() or []
    mine = {p["id"]: p for p in patients}
    others = [d["id"] for d in directory if not d["mine"]]
    st.markdown(hero("Patients", f"{len(mine)} assigned to you · {len(others)} assigned to other clinicians (locked)"),
                unsafe_allow_html=True)
    names = dict((k, n) for k, n, *_ in LANES)
    colours = dict((k, c) for k, _, c, _ in LANES)
    cols = st.columns(4, gap="medium")
    items = [("mine", pid) for pid in sorted(mine)] + [("locked", pid) for pid in others]
    for i, (kind, pid) in enumerate(items):
        with cols[i % 4]:
            if kind == "mine":
                p = mine[pid]
                lane = lane_of(p, alerts)
                live = p["last_reading"] if p["last_reading"] and p["status"] != "No data" else None
                hr = live.get("heart_rate") if live else None
                conds = "".join(f'<span class="sv-chip2">{c}</span>' for c in p["conditions"][:2]) \
                    or '<span class="sv-chip2 sv-chip-none">No listed conditions</span>'
                with st.container(key=f"pcard-{lane}-{pid}"):
                    st.markdown(f'<div class="sv-pc" style="--c:{colours[lane]}">'
                                f'<div class="sv-pc-top"><span class="sv-id">{pid}</span>'
                                f'<span class="sv-pc-pill"><span class="sv-dot"></span>{names[lane]}</span></div>'
                                f'<div class="sv-meta">{p["age"]} y · {p["risk_group"]} risk</div>'
                                f'<div class="sv-pc-live">{heart(hr, colours[lane])}'
                                f'<div class="sv-pc-spark">{monitor(p["strip"], colours[lane], 34, boxed=False, w=150)}</div></div>'
                                f'<div class="sv-pc-conds">{conds}</div></div>', unsafe_allow_html=True)
                    if st.button("Open record", key=f"pc-open-{pid}", width="stretch", icon=":material/arrow_forward:"):
                        st.session_state["patient"] = pid
                        st.rerun()
            else:
                with st.container(key=f"plock-{pid}"):
                    st.markdown(f'<div class="sv-pc sv-locked">'
                                f'<div class="sv-pc-top"><span class="sv-id">{pid}</span>'
                                f'<span class="sv-pc-pill sv-pill-lock">🔒 Locked</span></div>'
                                f'<div class="sv-meta">Assigned to another clinician</div>'
                                f'<div class="sv-pc-live"><span class="sv-heart sv-still"><b>––</b><i>bpm</i></span>'
                                f'<div class="sv-pc-spark sv-pc-hidden"></div></div>'
                                f'<div class="sv-pc-conds"><span class="sv-chip2 sv-chip-none">Vitals hidden</span></div></div>',
                                unsafe_allow_html=True)
                    if st.button("Request access", key=f"pc-lock-{pid}", width="stretch", icon=":material/lock:"):
                        try_open(pid)


def _fmt(v: str, x) -> str:
    if x is None:
        return "–"
    return f"{x:.1f}" if v in ("temperature", "glucose") else f"{x:.0f}"


REC_VIEWS = {"overview": "Overview", "heart_rate": "Heart rate", "spo2": "SpO2", "bp": "Blood pressure",
             "temperature": "Temperature", "glucose": "Glucose"}


def _rec_cell(w: dict, view: str) -> str:
    """One patient over one time window."""
    vit, n = w["vitals"] or {}, w["readings"]
    if not n:
        return '<td class="sv-rc sv-rc-none"><span>No data</span></td>'
    tone = " sv-rc-crit" if w["critical"] else (" sv-rc-warn" if w["warning"] else "")
    alerts = f'<span class="sv-rc-al">{w["alerts"]} alert{"s" if w["alerts"] != 1 else ""}</span>' if w["alerts"] else ""
    if view == "overview":
        def one(k, v, pick, unit=""):
            x = (vit.get(v) or {}).get(pick)
            return f'<div><i>{k}</i><b>{_fmt(v, x)}</b><small>{unit}</small></div>'
        sb, db = vit.get("systolic_bp") or {}, vit.get("diastolic_bp") or {}
        bp = f'{_fmt("systolic_bp", sb.get("avg"))}/{_fmt("diastolic_bp", db.get("avg"))}'
        ok = max(n - w["warning"] - w["critical"], 0)
        bar = (f'<div class="sv-rc-bar"><span style="flex:{ok};background:var(--green)"></span>'
               f'<span style="flex:{w["warning"]};background:var(--amber)"></span>'
               f'<span style="flex:{w["critical"]};background:var(--red)"></span></div>')
        return (f'<td class="sv-rc{tone}"><div class="sv-rc-grid">{one("HR", "heart_rate", "avg")}'
                f'{one("SpO2", "spo2", "min", "%")}<div><i>BP</i><b>{bp}</b></div>'
                f'{one("Temp", "temperature", "max", "°")}</div>{bar}'
                f'<div class="sv-rc-foot"><span>{n} readings</span>{alerts}</div></td>')
    if view == "bp":
        sb, db = vit.get("systolic_bp"), vit.get("diastolic_bp")
        if not sb:
            return '<td class="sv-rc sv-rc-none"><span>No data</span></td>'
        main = f'{_fmt("systolic_bp", sb["avg"])}<em>/</em>{_fmt("diastolic_bp", (db or {}).get("avg"))}'
        rng = f'SBP {sb["min"]:.0f}–{sb["max"]:.0f}'
        unit = "mmHg"
    else:
        x = vit.get(view)
        if not x:
            return '<td class="sv-rc sv-rc-none"><span>No data</span></td>'
        main, unit = _fmt(view, x["avg"]), VITALS[view][1]
        rng = f'{_fmt(view, x["min"])}–{_fmt(view, x["max"])}'
    return (f'<td class="sv-rc{tone}"><div class="sv-rc-main"><b>{main}</b><small>{unit}</small></div>'
            f'<div class="sv-rc-rng">range {rng}</div><div class="sv-rc-foot"><span>avg of {n}</span>{alerts}</div></td>')


def records_page(meta: dict):
    """Records: every one of my patients over 1, 2, 6, 12, 24 and 48 hours, side by side."""
    data = api("GET", "/records").json()
    board = api("GET", "/board").json()
    now_ = pd.Timestamp(data["feed_time"]) if data["feed_time"] else None
    status = {p["id"]: p for p in board["patients"]}
    names = dict((k, n) for k, n, *_ in LANES)
    colours = dict((k, c) for k, _, c, _ in LANES)
    st.markdown(hero("Records", f"{len(data['patients'])} patients · 1 to 48 hours side by side · "
                                f"data up to {hhmm(meta['feed_time'])} UTC"), unsafe_allow_html=True)
    c = st.columns([3.2, 1.3, 1], vertical_alignment="center")
    with c[0]:
        view = st.segmented_control("Show", list(REC_VIEWS), default="overview", key="recview",
                                    label_visibility="collapsed", format_func=REC_VIEWS.get) or "overview"
    pick = c[1].selectbox("Open", [p["id"] for p in data["patients"]], index=None, key="recopen",
                          placeholder="Open a patient…", label_visibility="collapsed")
    if pick:
        st.session_state.pop("recopen", None)
        st.session_state["patient"] = pick
        st.rerun()
    rows = []
    for p in data["patients"]:
        for h in data["hours"]:
            w = p["windows"][str(h)]
            r = {"patient": p["id"], "hours": h, "readings": w["readings"], "warning": w["warning"],
                 "critical": w["critical"], "alerts": w["alerts"]}
            for v in VITALS:
                x = (w["vitals"] or {}).get(v) or {}
                r.update({f"{v}_avg": x.get("avg"), f"{v}_min": x.get("min"), f"{v}_max": x.get("max")})
            rows.append(r)
    c[2].download_button("CSV", pd.DataFrame(rows).to_csv(index=False), "smart-vitals-records.csv", "text/csv",
                         icon=":material/download:", width="stretch", key="reccsv")
    # how much history exists: a 48 h column on a feed that started 3 h ago is marked as partial
    starts = [pd.Timestamp(p["data_from"]) for p in data["patients"] if p["data_from"]]
    span_h = (now_ - min(starts)).total_seconds() / 3600 if (now_ is not None and starts) else 0
    head = "".join(f'<th>{h} h{"<small>partial</small>" if h > span_h + 0.05 else ""}</th>' for h in data["hours"])
    body = ""
    for p in data["patients"]:
        b = status.get(p["id"])
        lane = lane_of(b, board["alerts"]) if b else "stable"
        body += (f'<tr><th class="sv-rp" style="--c:{colours[lane]}"><b>{p["id"]}</b>'
                 f'<small>{p["age"]} y · {p["risk_group"]} risk</small>'
                 f'<span class="sv-pc-pill"><span class="sv-dot"></span>{names[lane]}</span></th>'
                 + "".join(_rec_cell(p["windows"][str(h)], view) for h in data["hours"]) + "</tr>")
    legend = ('<div class="sv-rec-key"><span><i style="background:var(--green)"></i>Normal</span>'
              '<span><i style="background:var(--amber)"></i>had Warning readings</span>'
              '<span><i style="background:var(--red)"></i>had Critical readings</span>'
              + ("<span>Overview: average heart rate, lowest SpO2, average BP, highest temperature</span>"
                 if view == "overview" else f"<span>{REC_VIEWS[view]}: average, with the lowest and highest</span>")
              + "</div>")
    st.markdown(f'<div class="sv-rec-wrap"><table class="sv-rec"><thead><tr><th class="sv-rp">Patient</th>{head}'
                f'</tr></thead><tbody>{body}</tbody></table></div>{legend}', unsafe_allow_html=True)


def alerts_page(meta: dict):
    """Alerts sorted by what they ask of the clinician: critical pages, reviews, data problems, and what was handled."""
    open_ = api("GET", "/board").json()["alerts"]
    done = api("GET", "/alerts", params={"state": "acknowledged"}).json() or []
    by = {c: [a for a in open_ if alert_cat(a) == c] for c in ("page", "review", "data")}
    by["done"] = done[:30]
    st.markdown(hero("Alerts", f"{len(open_)} open · {len(done)} handled · data up to {hhmm(meta['feed_time'])} UTC"),
                unsafe_allow_html=True)
    hints = {"page": "Answer these first", "review": "Look when you can", "data": "Phones and sensors", "done": "Acknowledged or cleared"}
    names = {"page": "Critical", "review": "Review", "data": "Data problems", "done": "Handled"}
    st.markdown('<div class="sv-asum">' + "".join(
        f'<div class="sv-asum-c sv-c-{c}"><span class="sv-al-ico"><svg viewBox="0 0 24 24">{ICONS[c]}</svg></span>'
        f'<div><b>{len(done) if c == "done" else len(by[c])}</b><span>{names[c]}</span><small>{hints[c]}</small></div></div>'
        for c in by) + "</div>", unsafe_allow_html=True)
    pick = st.segmented_control("Show", ["all", "page", "review", "data", "done"], default="all", key="afilter",
                                label_visibility="collapsed",
                                format_func=lambda c: "All open" if c == "all" else names[c]) or "all"
    cats = ["page", "review", "data"] if pick == "all" else [pick]
    for c in cats:
        st.markdown(f'<div class="sv-asec sv-c-{c}"><span class="sv-dot"></span>{names[c]}<i>{len(by[c])}</i></div>',
                    unsafe_allow_html=True)
        for a in by[c]:
            alert_card(a, "all")
        if not by[c]:
            st.markdown('<div class="sv-empty">Nothing here right now.</div>', unsafe_allow_html=True)


def history_tab(pid: str):
    """Medical history: the cloud record a doctor reads before acting (profile, days, episodes, notes)."""
    h = api("GET", f"/patients/{pid}/history").json()
    pr = h["profile"]
    left, right = st.columns([2, 3], gap="large")
    with left:
        st.markdown("**Profile**")
        why = ", ".join(pr["risk_reasons"]) or "no risk factors recorded"
        since = pr["monitored_since"][:10] if pr["monitored_since"] else "not yet"
        st.markdown(f'<div class="sv-why" style="--c:{GREY}">Age <b>{pr["age"]}</b> · <b>{pr["risk_group"]}</b> risk '
                    f'({pr["risk_points"]} point(s))<div class="sv-muted">Because: {why}</div>'
                    f'<div class="sv-muted">Conditions: {", ".join(pr["conditions"]) or "none listed"} · '
                    f'previous admission: {"yes" if pr["prior_admission"] else "no"} · SpO2 scale {pr["spo2_scale"]} · '
                    f'monitored since {since}</div></div>', unsafe_allow_html=True)
        st.markdown("**Clinical notes**")
        with st.form("note", clear_on_submit=True):
            text = st.text_area("Add a note", height=80, placeholder="For example: phoned patient, feeling well, sensor re-seated.")
            if st.form_submit_button("Save note"):
                r = api("POST", f"/patients/{pid}/notes", json={"text": text})
                if r.status_code < 400:
                    st.rerun()
                else:
                    st.error("A note needs between 3 and 500 characters.")
        for n in h["notes"]:
            st.markdown(f'<div class="sv-why" style="--c:{GREY}">{n["text"]}<div class="sv-muted">{n["author"]} · '
                        f'{n["at"][:16].replace("T", " ")} UTC</div></div>', unsafe_allow_html=True)
        if not h["notes"]:
            st.caption("No notes yet. Notes cannot be edited or deleted: a correction is a new note.")
    with right:
        st.markdown(f"**Past episodes ({len(h['episodes'])})**")
        for e in h["episodes"]:
            colour = RED if e["level"] == "page" else AMBER
            v = e["vitals"] or {}
            vitals = " · ".join(f"{SHORT[k]} {v[k]:g}" for k in VITALS if v.get(k) is not None)
            if e["acknowledged_by"]:
                who = f'acknowledged by {e["acknowledged_by"]} after {e["response_seconds"]} s'
            else:
                who = "not acknowledged"
            state = "ongoing" if e["ongoing"] else f'lasted {e["minutes"]} min'
            st.markdown(f'<div class="sv-why" style="--c:{colour}"><b>{e["level"].upper()}</b> · '
                        f'{e["started"][:16].replace("T", " ")} UTC · {state}'
                        + (" · escalated to on-call" if e["escalated"] else "")
                        + f'<div class="sv-muted">{vitals}</div><div>{"; ".join(e["reasons"])}</div>'
                        f'<div class="sv-muted">{who}</div></div>', unsafe_allow_html=True)
        if not h["episodes"]:
            st.caption("No clinical episodes on record.")
        st.markdown("**Day by day** (lowest – average – highest)")
        if h["daily"]:
            cell = lambda x: "–" if x is None else f'{x["min"]:g} – {x["mean"]:g} – {x["max"]:g}'   # noqa: E731
            table = [{"Day": d["day"], "Readings": d["readings"], "Critical min": d["critical_minutes"],
                      "Warning min": d["warning_minutes"], **{VITALS[v][0]: cell(d[v]) for v in VITALS}} for d in h["daily"]]
            st.dataframe(pd.DataFrame(table), hide_index=True, width="stretch")
        else:
            st.caption("No readings stored yet.")
        if h["limit_changes"]:
            st.markdown("**Limit changes**")
            st.dataframe(pd.DataFrame(h["limit_changes"]), hide_index=True, width="stretch")

def patient_page(pid: str, meta: dict):
    p = api("GET", f"/patients/{pid}").json()
    if st.button("← Back to the board"):
        st.session_state.pop("patient")
        st.rerun()
    dq = p["data_quality"]
    live = p["last_reading"] if p["last_reading"] and p["status"] != "No data" else None
    with st.container(key="panel-head"):
        st.markdown(f'<div class="sv-tilehead"><div><span class="sv-title">Patient {pid}</span> {pill(p["status"])} '
                    f'<span class="sv-sub" style="margin-left:10px">data up to {hhmm(meta["feed_time"])} UTC</span></div>'
                    f'{heart(live.get("heart_rate") if live else None)}</div>{quality_chips(p)}', unsafe_allow_html=True)
    if p["status"] == "No data":
        st.error(f"No readings from this patient for {dq['minutes_since_last'] or '?'} minutes. Their last status is "
                 "not shown because it is out of date. Check the phone and sensor, or call the patient.")
    alerts = api("GET", f"/patients/{pid}/alerts").json()
    for a in [a for a in alerts if a["state"] == "open"]:      # the full description lives here, not on the board
        alert_card(a, "top")
    c = st.columns(5)
    c[0].metric("Risk group", p["risk_group"])
    c[1].metric("Age", p["age"])
    c[2].metric("Conditions", ", ".join(p["conditions"]) or "none")
    c[3].metric("Last reading", "–" if dq["minutes_since_last"] is None else f"{dq['minutes_since_last']} min ago")
    c[4].metric("Readings, last hour", f"{dq['readings_last_hour']} / 60")

    limits = api("GET", f"/patients/{pid}/thresholds").json()
    clinical = [a for a in alerts if a["kind"] == "clinical"]
    # Only the chosen section is drawn (tabs would draw all five on every refresh, which made the page slow).
    views = ["Trends", "Medical history", f"Alerts ({len(clinical)})", "Limits", "Data quality"]
    view = st.segmented_control("Section", views, default="Trends", key=f"pview-{pid}", label_visibility="collapsed") \
        or "Trends"
    tab_trend = view == "Trends"
    tab_history = view == "Medical history"
    tab_alerts = view.startswith("Alerts")
    tab_limits = view == "Limits"
    tab_data = view == "Data quality"
    if tab_history:
        history_tab(pid)

    if tab_trend:
        hours = st.segmented_control("Show the last", [1, 6, 24, 168], default=1, key=f"hours-{pid}", label_visibility="collapsed",
                                     format_func=lambda h: {1: "1 hour", 6: "6 hours", 24: "24 hours", 168: "7 days"}[h]) or 1
        rows = api("GET", f"/patients/{pid}/readings", params={"hours": hours}).json()
        if not rows:
            st.info("No readings stored for this patient.")
        else:
            df = pd.DataFrame(rows)
            df["sensor_time"] = pd.to_datetime(df["sensor_time"])
            end = pd.to_datetime(meta["feed_time"]) + timedelta(minutes=1)
            start = end - timedelta(hours=hours)
            df = df[df["sensor_time"] >= start]
            if not df.empty and df["sensor_time"].min() - start > timedelta(minutes=10):
                start = df["sensor_time"].min() - timedelta(minutes=1)   # no long empty run on the left of each chart
            shown = [v for v in VITALS if v != "glucose" or df["glucose"].notna().any()]
            cards = "".join(trend_card(df, v, limits, alerts, start, end) for v in shown)
            st.markdown(f'<div class="sv-trends">{cards}</div>', unsafe_allow_html=True)
            st.caption("Dashed red = this patient's Critical limits · dashed amber = Warning · ▼ red = page, amber = review · "
                       "a break in the line = no data (gaps are never joined up)")
    if tab_alerts:
        for a in clinical:
            alert_card(a, "p")
        if not clinical:
            st.info("No clinical alerts for this patient.")
    if tab_limits:
        st.caption("Limits apply to this patient only (R10). A Critical limit pages you when the 5-reading average crosses it, "
                   "even if the model disagrees. A range you set can turn a model alert into a review, but can never "
                   "silence a broken limit. Every change needs a reason and is logged.")
        table = [{"Vital": VITALS[v][0], "Critical below": l["crit_low"], "Warning below": l["warn_low"],
                  "Warning above": l["warn_high"], "Critical above": l["crit_high"],
                  "Set by": "default" if l["updated_by"] == "system" else l["updated_by"]} for v, l in limits.items()]
        st.dataframe(pd.DataFrame(table), hide_index=True, width="stretch")
        if st.session_state["role"] == "oncall":
            st.info("Only the assigned clinician or an admin can change limits.")
        else:
            vital = st.selectbox("Change limits for", list(VITALS), format_func=lambda v: VITALS[v][0])
            cur = limits.get(vital, {})
            with st.form("limits"):
                cc = st.columns(4)
                names = (("crit_low", "Critical below"), ("warn_low", "Warning below"), ("warn_high", "Warning above"),
                         ("crit_high", "Critical above"))
                vals = {n: cc[i].number_input(label, value=cur.get(n), step=0.5, format="%.1f", key=f"{vital}-{n}")
                        for i, (n, label) in enumerate(names)}
                reason = st.text_input("Clinical reason (required, goes in the audit log)")
                if st.form_submit_button("Save limits", type="primary"):
                    r = api("PUT", f"/patients/{pid}/thresholds/{vital}", json={**vals, "reason": reason})
                    if r.status_code < 400:
                        st.success("Saved")
                    else:
                        st.error(str(r.json().get("detail", "Could not save")))
            with st.form("scale"):
                scale = st.radio("SpO2 scale", [1, 2], index=p["spo2_scale"] - 1, horizontal=True,
                                 format_func=lambda s: "Scale 1 (usual)" if s == 1 else "Scale 2 (prescribed target 88–92%)")
                why = st.text_input("Clinical reason (required)")
                if st.form_submit_button("Save SpO2 scale"):
                    r = api("PUT", f"/patients/{pid}/spo2-scale", json={"spo2_scale": scale, "reason": why})
                    if r.status_code < 400:
                        st.success("Saved")
                    else:
                        st.error(str(r.json().get("detail", "Could not save")))
        changes = api("GET", f"/patients/{pid}/changes").json()
        st.markdown("**Change history**")
        if changes:
            st.dataframe(pd.DataFrame(changes), hide_index=True, width="stretch")
        else:
            st.caption("No changes yet: this patient is on the default limits.")
    if tab_data:
        st.caption("How far can this patient's status be trusted? Counted over the last hour of readings.")
        d = st.columns(5)
        d[0].metric("Readings received", f"{dq['readings_last_hour']} / 60")
        d[1].metric("SpO2 missing", "–" if dq["missing_spo2_pct"] is None else f"{dq['missing_spo2_pct']}%")
        d[2].metric("Arrived late", dq["late_last_hour"])
        d[3].metric("Sensor faults", dq["faults_last_hour"])
        d[4].metric("Messages rejected", dq["rejected_last_hour"])
        for a in [a for a in alerts if a["kind"] == "sensor"][:5]:
            alert_card(a, "d")
        mine = [r for r in api("GET", "/rejected").json() if r["patient_id"] == pid]
        if mine:
            st.markdown("**Rejected messages** (the phone sent something outside the contract)")
            st.dataframe(pd.DataFrame(mine)[["sensor_time", "msg_id", "problems"]], hide_index=True, width="stretch")

def audit_page():
    """Admin only: who viewed or changed what, and the messages the system refused."""
    st.markdown(hero("Audit", "who viewed or changed what, and messages the system refused"), unsafe_allow_html=True)
    with st.container(key="panel-rejected"):
        st.markdown("**Rejected messages** (contract failures)")
        st.dataframe(pd.DataFrame(api("GET", "/rejected").json()), width="stretch", hide_index=True)
    with st.container(key="panel-audit"):
        st.markdown("**Audit log**")
        st.dataframe(pd.DataFrame(api("GET", "/audit").json()), width="stretch", hide_index=True)


if "token" not in st.session_state:
    login_page()
else:
    st.session_state["_full_run"] = True
    info = api("GET", "/meta").json()
    board = api("GET", "/board").json()
    side, main = st.columns([1, 5.2], gap="medium")
    with side:
        page = sidebar(board["patients"], board["alerts"])
    with main:
        refresh = topbar(board["alerts"], info["refresh_seconds"])

        @st.fragment(run_every=info["refresh_seconds"] if refresh else None)
        def body():
            if not st.session_state.pop("_full_run", False):
                _MEMO.clear()                  # an auto-refresh reads fresh data; within one render nothing is fetched twice
            meta = api("GET", "/meta").json()
            idle = meta.get("seconds_since_any_reading")
            if idle is None:
                st.warning("No readings have arrived yet. Statuses will appear when phones start sending.")
            elif idle > 120:
                st.error(f"⚠️ No reading from ANY phone for {idle // 60} min {idle % 60} s. The feed may be down: what you see "
                         f"below is the state at {hhmm(meta['feed_time'])} UTC, not now.")
            if page == "Alerts":
                alerts_page(meta)
            elif page == "Audit":
                audit_page()
            elif page == "Records" and "patient" not in st.session_state:
                records_page(meta)
            elif page == "Patients" and "patient" not in st.session_state:
                patients_page(meta)
            elif "patient" in st.session_state:
                patient_page(st.session_state["patient"], meta)
            else:
                home_page(meta)

        body()
        st.markdown('<div class="sv-foot">Simulated patients only · educational prototype, not a medical device</div>',
                    unsafe_allow_html=True)
