# 3d-model-tracker

**Version:** 1.0.0

A Python gallery application for browsing 3MF and STL 3D model files on Windows.

The application displays embedded 3MF thumbnails when available and generates preview images for STL files and 3MF files without embedded previews.

## Requirements

- Python 3.10 or newer

## Installation

Install the dependencies from `requirements.txt`:

```powershell
py -m pip install -r requirements.txt
```

## Run

```powershell
py main.py
```

Select a folder with the **Browse...** button, or enter a folder path directly. Use **Search** to filter models by filename and enable **Include subfolders** to scan recursively. Each model card also displays the file's last modified date. Use **Sort by** to order the gallery by name, newest modified date, or highest star rating. Right-click a preview to rename the model (its extension is preserved) or choose **Delete file...** to permanently delete it after confirming.

The application remembers the most recently scanned folder and restores it the next time it starts.

## Ratings and favorites

Each model card includes a favorite button and five star buttons. Click a star to set or clear that rating, and use **Favorites only** or **Minimum rating** to filter the gallery.

Ratings and favorites are stored locally in a SQLite database. On Windows, the database is saved under `%APPDATA%\3d-model-tracker\preferences.sqlite3`. SQLite is included with Python and requires no additional dependency.
