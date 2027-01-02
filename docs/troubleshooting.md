# Backend startup troubleshooting

Run these from the repository root (the folder containing `app.py`). Setup steps are in the [README](../README.md).

## Port 8000 is already in use

On Windows, the error includes `[WinError 10048]` (it may appear in lowercase). Find the process ID:

```
netstat -ano | findstr :8000
```

The last number on the `LISTENING` line is the process ID. On macOS/Linux, use `lsof -i :8000`.

Stop that process if it is safe to do so, or use another port:

```
python -m uvicorn app:app --port 8001
```

To use the frontend with this port, change `proxy` in `frontend/package.json` to port 8001 and restart the frontend. Don't commit this local change.

## Could not import module "app"

Check that your terminal is in the repository root, then run the command again.

## Python dependencies are missing

Activate your virtual environment if you use one, then run:

```
python -m pip install -r requirements.txt
```

## Frontend dependencies are missing

Check that Node.js and npm work, then install:

```
node --version
npm --version
npm install --prefix frontend
```