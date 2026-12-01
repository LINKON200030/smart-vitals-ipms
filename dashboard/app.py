# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Clinician dashboard (R8, Output 2): who needs attention now, the trend behind it, and how far the data can be trusted.

It is a separate service that only talks to the API: it never reads the database.

Look and feel ("Grey"): a calm black-and-white layout with a sidebar, a top bar and a light/dark switch. Colour is kept
for one job only, the patient's status: red = act now, amber = review, grey = the data cannot be trusted, green = stable,
and colour always comes with a word. Only live signals move: a pulsing dot on a reading less than three minutes old and
a heart that beats at the patient's real, latest heart rate. No waveform is ever invented, and all motion stops when the
computer asks for reduced motion.

AI is kept small: an "Ask AI" button that answers from the live board, and an AI alert that pops up on its own when a
patient is paged.

Run:  streamlit run dashboard/app.py      (needs the API; set API_URL if it is not on localhost:8000)
"""
from __future__ import annotations

import os
import re
from datetime import timedelta

import pandas as pd
import plotly.graph_objects as go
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
[class*="st-key-ack-"] button[data-testid^="stBaseButton-primary"], .st-key-aiview button {background: var(--red) !important; border: none;}
[class*="st-key-ack-"] button[data-testid^="stBaseButton-primary"] p, .st-key-aiview button p {color: #fff !important;}
[data-testid="stPopoverBody"], [data-testid="stToast"] {background: var(--card) !important; border: 1px solid var(--line);
  border-radius: 18px; box-shadow: var(--shadow);}
[data-testid="stPopoverBody"] * {color: var(--ink);}
button[data-variant="pills"] {background: var(--card2) !important; border: 1px solid var(--line) !important; border-radius: 999px !important;}
button[data-variant="pills"] p {color: var(--ink) !important; font-weight: 600;}
button[data-variant="pills"][aria-checked="true"] {background: var(--ink) !important;}
button[data-variant="pills"][aria-checked="true"] p {color: var(--bg) !important;}
[data-testid="stToggle"] p, [data-testid="stCheckbox"] p {font-weight: 600;}
.st-key-live label > div:nth-of-type(1) {background: var(--faint) !important;}
.st-key-live label[data-selected="true"] > div:nth-of-type(1) {background: var(--green) !important;}
.st-key-live label > div:nth-of-type(1) > div {background: #fff !important;}
.sv-ai {display: inline-block; width: 16px; height: 16px; border-radius: 50%%; vertical-align: -3px; margin-right: 8px;
  background: radial-gradient(circle at 35%% 30%%, #fff, %(grey)s 70%%); animation: sv-glow 2.8s ease-in-out infinite;}
@keyframes sv-glow {0%%, 100%% {opacity: .65;} 50%% {opacity: 1;}}
.sv-answer {font-size: .86rem; line-height: 1.55; padding: 12px 14px; border-radius: 14px; background: var(--card2); border: 1px solid var(--line);}
.sv-answer small {display: block; color: var(--muted); font-size: .7rem; margin-top: 6px;}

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

/* The AI alert: pops up on its own, bottom right */
.st-key-aialert {position: fixed; right: 24px; bottom: 24px; width: 360px; z-index: 1001; padding: 16px; border-radius: 18px;
  background: var(--card); border: 1px solid var(--line); border-left: 4px solid var(--red); box-shadow: 0 24px 50px -20px rgba(0,0,0,.45);
  animation: sv-in .45s ease-out;}
@keyframes sv-in {from {transform: translateY(16px); opacity: 0;} to {transform: none; opacity: 1;}}
.sv-aihead {display: flex; align-items: center; gap: 4px; font-size: .8rem;} .sv-aihead b {color: var(--ink);}
.sv-aihead span {color: var(--muted); margin-left: 6px; font-size: .74rem;}
.sv-aitext {font-size: .88rem; line-height: 1.5; margin-top: 8px;} .sv-aitext span {color: var(--muted);}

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

@media (prefers-reduced-motion: reduce) {.stApp, .stApp * {animation: none !important; transition: none !important;}}
</style>"""
# The data table is drawn on a canvas that only knows Streamlit's light theme, so in dark mode it is inverted.
st.markdown(CSS % dict(T, dfdark='[data-testid="stDataFrame"] {filter: invert(.92) hue-rotate(180deg);}' if DARK else ""),
            unsafe_allow_html=True)


def api(method: str, path: str, **kw):
    headers = {"Authorization": f"Bearer {st.session_state.get('token', '')}"}
    try:
        r = requests.request(method, API + path, headers=headers, timeout=10, **kw)
    except requests.RequestException:
        # Tell the truth: never show old numbers as if they were live.
        st.error("⚠️ Cannot reach the Smart Vitals API. Nothing on this screen is live. "
                 "Patients are still monitored by their phones; call the on-call team if this lasts.")
        st.stop()
    if r.status_code == 401 and "token" in st.session_state:
        st.session_state.clear()
        st.rerun()
    return r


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


def monitor(strip: list, colour: str, height: int = 54, boxed: bool = True) -> str:
    """The patient's real heart rate over the last 60 minutes, drawn like a small bedside monitor. The line breaks
    where nothing arrived, it is a flat dashed line when nothing arrived at all, and the newest point pulses only if
    it is less than three minutes old. Nothing is invented."""
    w, n = 320, max(len(strip), 1)
    step = w / n
    vals = [None if s is None else s.get("hr") for s in strip]
    seen = [v for v in vals if v is not None]
    if not seen:
        svg = (f'<path d="M0 {height / 2} H{w}" stroke="{colour}" stroke-width="2" stroke-dasharray="5 7" fill="none"/>')
    else:
        lo, hi = min(seen) - 5, max(seen) + 5
        d, pen, last = [], False, None
        for i, v in enumerate(vals):
            if v is None:
                pen = False
                continue
            x, y = i * step + step / 2, height - 4 - (v - lo) / (hi - lo) * (height - 8)
            d.append(f"{'L' if pen else 'M'}{x:.1f} {y:.1f}")
            pen, last = True, (x, y, i)
        svg = f'<path d="{" ".join(d)}" fill="none" stroke="{colour}" stroke-width="2" stroke-linejoin="round"/>'
        if last and last[2] >= n - 3:
            svg += (f'<circle cx="{last[0]:.1f}" cy="{last[1]:.1f}" r="2.6" fill="{colour}"/><circle class="sv-ping" '
                    f'cx="{last[0]:.1f}" cy="{last[1]:.1f}" r="2.6" fill="none" stroke="{colour}" stroke-width="1.2"/>')
    pic = (f'<svg viewBox="0 0 {w} {height}" preserveAspectRatio="none" style="height:{height}px" role="img" '
           f'aria-label="Heart rate over the last hour">{svg}</svg>')
    return f'<div class="sv-monitor">{pic}</div>' if boxed else f'<div class="sv-line">{pic}</div>'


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
    pages = ["Triage board", "Patients", "Alerts"] + (["Audit"] if role == "admin" else [])
    icons = {"Triage board": ":material/grid_view:", "Patients": ":material/group:", "Alerts": ":material/notifications:",
             "Audit": ":material/history:"}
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
    """As in the design: search, Ask AI, live, alerts bell, light/dark, who is logged in, log out."""
    role, user = st.session_state["role"], st.session_state["user"]
    with st.container(key="topbar"):
        c = st.columns([3.0, 1.05, 1.85, 0.6, 0.95, 1.5, 1.05], vertical_alignment="center")
        c[0].text_input("Search", key="search", placeholder="Search patients", icon=":material/search:")
        with c[1].popover("Ask AI", icon=":material/auto_awesome:", width="stretch"):
            ask_ai()
        live = c[2].toggle(f"Live · every {refresh} s", value=True, key="live", help="Turn off while you fill in a form.")
        c[3].button(str(len(alerts)), key="bell", icon=":material/notifications:", on_click=go_alerts,
                    help="Open alerts", width="stretch")
        with c[4]:
            st.segmented_control("Theme", ["Light", "Dark"], default="Light", key="theme", label_visibility="collapsed",
                                 format_func=lambda t: ":material/light_mode:" if t == "Light" else ":material/dark_mode:")
        initials = "".join(w[0] for w in user.replace(".", " ").split()[:2]).upper()
        name = user.replace("dr.", "Dr ").title() if user.startswith("dr.") else user
        c[5].markdown(f'<div class="sv-user"><span class="sv-avatar">{initials}</span><span><b>{name}</b>'
                      f'<small>{role.title()}</small></span></div>', unsafe_allow_html=True)
        if c[6].button("Log out", key="logout", icon=":material/logout:", width="stretch"):
            st.session_state.clear()
            st.rerun()
    return live


# ------------------------------------------------------------------ AI, kept small
QUESTIONS = ["Who should I see first?", "Summarise the board"]


def short_why(reasons: list) -> str:
    """The first reason without its working-out, plus how many more there are."""
    if not reasons:
        return ""
    more = len(reasons) - 1
    return reasons[0].split(" (")[0] + (f" (+{more} more)" if more > 0 else "")


def ai_answer(question: str, patients: list, alerts: list) -> str:
    """Answers from the live board only: the model's statuses, the alerts and their reasons. Nothing is made up,
    and the clinician still decides."""
    q = question.lower()
    lanes = {key: [p for p in patients if lane_of(p, alerts) == key] for key, *_ in LANES}
    why = {a["patient_id"]: short_why(a["reasons"]) for a in alerts if a["reasons"]}
    ids = [p["id"] for p in patients if p["id"].lower() in q]
    if ids:
        p = next(x for x in patients if x["id"] == ids[0])
        lane = dict((k, n) for k, n, *_ in LANES)[lane_of(p, alerts)]
        r = p["last_reading"] or {}
        nums = ", ".join(f"{VITALS[k][0]} {r[k]:g} {VITALS[k][1]}" for k in VITALS if r.get(k) is not None)
        flags = "; ".join(p["data_quality"]["flags"])
        return (f"<b>{p['id']}</b> is in <b>{lane}</b> (status {p['status']}, {p['risk_group']} risk). "
                + (f"Latest: {nums}. " if nums and p["status"] != "No data" else "")
                + (f"Why: {why[p['id']]}. " if p["id"] in why else "")
                + (f"Data: {flags}." if flags else ""))
    if "first" in q or "who" in q or "see" in q:
        order = lanes["act"] + lanes["review"] + lanes["data"]
        if not order:
            return "Nobody needs you right now: every patient is stable."
        return "In this order:<br>" + "<br>".join(
            f"{i + 1}. <b>{p['id']}</b> · {dict((k, n) for k, n, *_ in LANES)[lane_of(p, alerts)]}"
            + (f" · {why[p['id']]}" if p["id"] in why else "") for i, p in enumerate(order[:5]))
    if "summ" in q or "board" in q or "how" in q:
        parts = [f"{len(lanes[k])} {n.lower()}" for k, n, *_ in LANES]
        hot = ", ".join(p["id"] for p in lanes["act"]) or "nobody"
        return f"{len(patients)} patients: {', '.join(parts)}. Paged now: <b>{hot}</b>."
    return "I can answer: who to see first, a summary of the board, or about one patient (type their ID, e.g. P001)."


def ask_ai():
    st.markdown('<span class="sv-ai"></span><b>Ask AI</b>', unsafe_allow_html=True)
    quick = st.pills("Quick questions", QUESTIONS, key="ai_quick", label_visibility="collapsed")
    typed = st.text_input("Your question", key="ai_q", placeholder="e.g. Why was P001 paged?")
    question = typed or quick
    if question:
        board = api("GET", "/board").json()
        st.markdown(f'<div class="sv-answer">{ai_answer(question, board["patients"], board["alerts"])}'
                    '<small>From the live board and the model\'s scores. Decision support only: you decide.</small></div>',
                    unsafe_allow_html=True)


def ai_alert(alerts: list):
    """Pops up on its own, bottom right, when a patient is paged and nobody has answered yet."""
    gone = st.session_state.setdefault("ai_dismissed", set())
    waiting = [a for a in alerts if a["kind"] == "clinical" and a["level"] == "page" and a["state"] == "open"
               and a["id"] not in gone]
    if not waiting:
        return
    a = max(waiting, key=lambda x: x["first_sensor_time"] or "")
    why = short_why(a["reasons"]) or "the model scored the latest readings as Critical"
    conf = f" · {a['confidence']:.0%} sure" if a["confidence"] is not None else ""
    with st.container(key="aialert"):
        st.markdown(f'<div class="sv-aihead"><span class="sv-ai"></span><b>AI alert</b><span>since {hhmm(a["first_sensor_time"])} UTC'
                    f'{conf}</span></div><div class="sv-aitext"><b>{a["patient_id"]} needs you now.</b> '
                    f'<span>{why}.</span></div>', unsafe_allow_html=True)
        c = st.columns(2)
        if c[0].button("View patient", key="aiview", width="stretch"):
            st.session_state["patient"] = a["patient_id"]
            st.rerun()
        if c[1].button("Dismiss", key="aidismiss", width="stretch"):
            gone.add(a["id"])
            st.rerun()


def alert_card(a: dict, key: str):
    if a["kind"] == "sensor":
        colour, title = GREY, f"CHECK DATA · {a['patient_id']}"
    elif a["level"] == "review":
        colour, title = AMBER, f"REVIEW · {a['patient_id']}"
    else:
        colour, title = RED, f"PAGE · {a['patient_id']}"
    with st.container(key=f"card-{key}-{a['id']}"):
        extra = ("  ·  ⏫ escalated to on-call" if a["escalated_at"] else "") + \
                ("  ·  📱 also raised on the phone while offline" if a["seen_on_phone"] else "")
        v = a["vitals"] or {}
        vitals = "  ·  ".join(f"{VITALS[k][0]} <b>{v[k]:g}</b> {VITALS[k][1]}" for k in VITALS if v.get(k) is not None)
        why = "; ".join(a["reasons"]) if a["reasons"] else ""
        st.markdown(f'<div class="sv-why" style="--c:{colour}"><b>{title}</b> · since {hhmm(a["first_sensor_time"])} UTC{extra}'
                    + (f'<div class="sv-muted">{vitals}</div>' if vitals else "")
                    + (f'<div style="margin-top:4px">Why: {why}</div>' if why else "") + "</div>",
                    unsafe_allow_html=True)
        meta = f"{a['readings']} reading(s) in this episode"
        if a["confidence"] is not None:
            meta += f" · model confidence {a['confidence']:.0%}"
        meta += " · episode ended" if a["ended_at"] else " · ongoing"
        c = st.columns([3, 2], vertical_alignment="center")
        c[0].caption(meta)
        if a["state"] == "open":
            label = "Acknowledge" if a["kind"] == "clinical" and a["level"] == "page" else "Mark as seen"
            if c[1].button(label, key=f"ack-{key}-{a['id']}", width="stretch",
                           type="primary" if label == "Acknowledge" else "secondary"):
                api("POST", f"/alerts/{a['id']}/ack")
                st.rerun()
        else:
            c[1].caption(f"✓ {a['acknowledged_by']} at {hhmm(a['acknowledged_at'])} UTC")


def chart(df: pd.DataFrame, vital: str, limits: dict, personal: list, alerts: list, x_range: list) -> go.Figure:
    name, unit = VITALS[vital]
    colour = INK
    times, values = with_gaps(list(df["sensor_time"]), [None if pd.isna(v) else v for v in df[vital]])
    fig = go.Figure()
    lim = limits.get(vital, {})
    lo, hi = lim.get("crit_low"), lim.get("crit_high")
    if vital in personal and (lo is not None or hi is not None):      # the patient's own range, as a band
        seen = [v for v in values if v is not None]
        fig.add_hrect(y0=lo if lo is not None else min(seen + [hi]) - 5, y1=hi if hi is not None else max(seen + [lo]) + 5,
                      fillcolor=colour, opacity=0.10, line_width=0, annotation_text="this patient's own range",
                      annotation_position="top left", annotation_font_size=10, annotation_font_color=colour)
    for bound, line_colour, label, where in ((lo, RED, "Critical below", "bottom right"), (hi, RED, "Critical above", "top right"),
                                             (lim.get("warn_low"), AMBER, "Warning below", "bottom right"),
                                             (lim.get("warn_high"), AMBER, "Warning above", "top right")):
        if bound is not None:
            fig.add_hline(y=bound, line=dict(color=line_colour, dash="dot", width=1), annotation_text=f"{label} {bound:g}",
                          annotation_position=where, annotation_font_size=10, annotation_font_color=line_colour)
    # A soft glow under the real line: the same readings, drawn wider and faint. Gaps are never joined.
    fig.add_trace(go.Scatter(x=times, y=values, mode="lines", line=dict(color=colour, width=9), opacity=0.14,
                             connectgaps=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=times, y=values, mode="lines", line=dict(color=colour, width=2.2), connectgaps=False,
                             hovertemplate="%{x|%H:%M} · %{y:g} " + unit + "<extra></extra>"))
    crit = df[(df["status"] == "Critical") & df[vital].notna()]
    fig.add_trace(go.Scatter(x=crit["sensor_time"], y=crit[vital], mode="markers", hoverinfo="skip",
                             marker=dict(color=RED, size=5, line=dict(color=T["card"], width=1))))
    for a in alerts:                                                   # mark alerts on the line: ▼ page, ○ review
        if a["kind"] != "clinical":
            continue
        t = pd.to_datetime(a["first_sensor_time"])
        near = df[df[vital].notna()]
        if near.empty:
            continue
        y = near.iloc[(near["sensor_time"] - t).abs().argsort().iloc[0]][vital]
        page = a["level"] == "page"
        fig.add_trace(go.Scatter(x=[t], y=[y], mode="markers", hoverinfo="skip",
                                 marker=dict(symbol="triangle-down" if page else "circle-open", size=15,
                                             color=RED if page else AMBER, line=dict(width=2))))
    fig.update_layout(height=235, margin=dict(l=8, r=8, t=36, b=8), showlegend=False, paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)", font=dict(color=INK, family="Plus Jakarta Sans, Inter, sans-serif"),
                      title=dict(text=f"<span style='color:{colour}'>●</span> <b>{name}</b> ({unit})", font_size=14))
    fig.update_xaxes(range=x_range, gridcolor=GRID, zeroline=False)   # the same time axis on every chart
    fig.update_yaxes(gridcolor=GRID, zeroline=False)
    return fig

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
                                 icon=":material/check:", type="primary" if paged else "secondary"):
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
    ai_alert(data["alerts"])


def patients_page(meta: dict):
    """Every patient in one list, to find someone quickly."""
    data = api("GET", "/board").json()
    patients, alerts = data["patients"], data["alerts"]
    st.markdown(hero("Patients", f"{len(patients)} patients · data up to {hhmm(meta['feed_time'])} UTC"),
                unsafe_allow_html=True)
    names = dict((k, n) for k, n, *_ in LANES)
    rows = [{"Patient": p["id"], "Lane": names[lane_of(p, alerts)], "Status": p["status"], "Risk": p["risk_group"],
             "Age": p["age"], "Conditions": ", ".join(p["conditions"]) or "–",
             "Last reading": hhmm((p["last_reading"] or {}).get("sensor_time")), "Open alerts": p["open_alerts"]}
            for p in patients]
    with st.container(key="panel-patients"):
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        c = st.columns([2, 1, 4], vertical_alignment="bottom")
        pick = c[0].selectbox("Open a patient", [p["id"] for p in patients])
        if c[1].button("Open", key="open-list", width="stretch") and pick:
            st.session_state["patient"] = pick
            st.rerun()


def alerts_page(meta: dict):
    """Every open alert in one place, grouped by what it asks of the clinician."""
    alerts = api("GET", "/board").json()["alerts"]
    st.markdown(hero("Alerts", f"{len(alerts)} open · data up to {hhmm(meta['feed_time'])} UTC"), unsafe_allow_html=True)
    groups = [("Pages", RED, "Answer these first", [a for a in alerts if a["kind"] == "clinical" and a["level"] == "page"]),
              ("Reviews", AMBER, "Look when you can", [a for a in alerts if a["kind"] == "clinical" and a["level"] == "review"]),
              ("Data problems", GREY, "Phones and sensors", [a for a in alerts if a["kind"] == "sensor"])]
    for col, (name, colour, hint, items) in zip(st.columns(3, gap="medium"), groups):
        with col:
            st.markdown(lane_head(name, colour, hint, len(items)), unsafe_allow_html=True)
            for a in items:
                alert_card(a, "all")
            if not items:
                st.markdown('<div class="sv-empty">Nothing here.</div>', unsafe_allow_html=True)
    ai_alert(alerts)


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
    now = [a for a in api("GET", "/board").json()["alerts"] if a["patient_id"] == pid]
    for a in now:                                        # the full description lives here, not on the board
        alert_card(a, "top")
    c = st.columns(5)
    c[0].metric("Risk group", p["risk_group"])
    c[1].metric("Age", p["age"])
    c[2].markdown(f'<div class="sv-glass sv-metricish"><small>Conditions</small><b>{", ".join(p["conditions"]) or "none"}</b></div>',
                  unsafe_allow_html=True)
    c[3].metric("Last reading", "–" if dq["minutes_since_last"] is None else f"{dq['minutes_since_last']} min ago")
    c[4].metric("Readings, last hour", f"{dq['readings_last_hour']} / 60")

    alerts = api("GET", f"/patients/{pid}/alerts").json()
    limits = api("GET", f"/patients/{pid}/thresholds").json()
    clinical = [a for a in alerts if a["kind"] == "clinical"]
    tab_trend, tab_history, tab_alerts, tab_limits, tab_data = st.tabs(
        ["Trends", "Medical history", f"Alerts ({len(clinical)})", "Limits for this patient", "Data quality"])
    with tab_history:
        history_tab(pid)

    with tab_trend:
        hours = st.radio("Show the last", [1, 6, 24, 168], index=0, horizontal=True,
                         format_func=lambda h: {1: "1 hour", 6: "6 hours", 24: "24 hours", 168: "7 days"}[h])
        rows = api("GET", f"/patients/{pid}/readings", params={"hours": hours}).json()
        if not rows:
            st.info("No readings stored for this patient.")
        else:
            df = pd.DataFrame(rows)
            df["sensor_time"] = pd.to_datetime(df["sensor_time"])
            end = pd.to_datetime(meta["feed_time"])
            x_range = [end - timedelta(hours=hours), end + timedelta(minutes=1)]
            cols = st.columns(2)
            shown = [v for v in VITALS if v != "glucose" or df["glucose"].notna().any()]
            for i, v in enumerate(shown):
                with cols[i % 2], st.container(key=f"panel-chart-{v}"):
                    st.plotly_chart(chart(df, v, limits, p["personal_limits"], alerts, x_range), width="stretch",
                                    key=f"c-{v}", config={"displayModeBar": False})
            st.caption("▼ page · ○ review · red dots = Critical readings · dotted lines = this patient's limits · "
                       "a break in the line = no data (gaps are never joined up)")
    with tab_alerts:
        for a in clinical:
            alert_card(a, "p")
        if not clinical:
            st.info("No clinical alerts for this patient.")
    with tab_limits:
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
    with tab_data:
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
    info = api("GET", "/meta").json()
    board = api("GET", "/board").json()
    side, main = st.columns([1, 5.2], gap="medium")
    with side:
        page = sidebar(board["patients"], board["alerts"])
    with main:
        refresh = topbar(board["alerts"], info["refresh_seconds"])

        @st.fragment(run_every=info["refresh_seconds"] if refresh else None)
        def body():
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
            elif page == "Patients" and "patient" not in st.session_state:
                patients_page(meta)
            elif "patient" in st.session_state:
                patient_page(st.session_state["patient"], meta)
            else:
                home_page(meta)

        body()
        st.markdown('<div class="sv-foot">Simulated patients only · educational prototype, not a medical device</div>',
                    unsafe_allow_html=True)
