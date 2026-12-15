# Quick Chromium on Streamlit

A Chromium browser running on a server, controlled from a Streamlit page. Two ways to run it:

## A) Full desktop (Docker: Railway, Render, Fly, a VPS...)
Real Linux desktop (Openbox + Chromium + terminal) streamed with noVNC inside a Streamlit tab, plus a Files tab.

    docker build -t quick-chromium-streamlit .
    docker run -p 8080:8080 -e DESKTOP_PASSWORD='long-unique-password' quick-chromium-streamlit

Open http://localhost:8080 and log in (user `admin`, or `DESKTOP_USER`). Same variables as before:
`DESKTOP_PASSWORD`, `DESKTOP_USER`, `PORT` (8080), `PRIVATE_MODE=true`. Give it 1.5-2 GB RAM.
Optional volume at `/home/desk` keeps the browser profile and files.

How it fits together: nginx owns the public port and the login; `/` -> Streamlit,
`/novnc/` + `/websockify` -> the desktop stream, `/files/` -> file manager.

## B) Lite mode (plain Streamlit, incl. Streamlit Community Cloud)
Headless Chromium + live screenshots you click on and type into. Uses only Streamlit's single port.

    pip install -r requirements.txt
    sudo apt install chromium          # or: playwright install chromium
    DESKTOP_PASSWORD='long-unique-password' streamlit run streamlit_app.py

On Streamlit Community Cloud: push this folder to GitHub (`requirements.txt` and `packages.txt` are
included) and set `DESKTOP_PASSWORD` under Secrets. Without a password, one is generated and printed in the logs.

Limits of lite mode: no right-click, drag, or file-upload dialogs inside pages; video is choppy; one browser
is shared by everyone who has the password. Use mode A for those.

## Security
Anyone with the password controls the browser and anything you are logged in to. Use a long unique password,
`PRIVATE_MODE=true` on shared setups, and don't store secrets on the machine.
Chromium runs with `--no-sandbox` (normal in containers). Respect the sites you visit and your host's terms.
