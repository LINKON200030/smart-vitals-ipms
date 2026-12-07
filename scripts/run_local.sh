#!/bin/sh
# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
# Run without Docker or MQTT, for a quick look: API + dashboard on SQLite, fed by scripts/replay.py.
#   sh scripts/run_local.sh      then open http://localhost:8501   (logins are printed by the README)
export PYTHONPATH="$(pwd)/src:$(pwd)" DATABASE_URL="sqlite:///./smartvitals.db"
uvicorn app.main:app --port 8000 --timeout-keep-alive 75 &
sleep 10   # let the API start and create the demo users first
python scripts/replay.py &
streamlit run dashboard/app.py --server.port 8501 --browser.gatherUsageStats false
