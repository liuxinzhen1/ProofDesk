@echo off
cd /d D:\test_codex\ProofDesk
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 > .uvicorn.run.log 2>&1
