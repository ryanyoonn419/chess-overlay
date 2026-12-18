# Chess Overlay

A small Windows app that watches a chess board on your screen, asks Stockfish for the
best moves and draws them as arrows on top of the board. You make the moves yourself.

![The Chess Overlay panel](docs/panel.png)

> **Fair play:** use this for analysis, puzzles and games against computers. Engine help in
> games against people breaks Chess.com's fair-play rules, at any strength setting, and gets
> accounts banned.

## Features

- Up to three arrows: **green** is the best move, **orange** and **purple** are alternatives
- Evaluation and search depth for each move in the panel
- Puzzle mode, which picks up each new position automatically
- Bot strength from about 1000 to 2500 Elo, or maximum
- Optional search for sound piece sacrifices (teal arrow), an approximation of `!!` moves
- Reads the board from screenshots and runs the engine on your own PC. The only download the
  project makes itself is Stockfish, during setup.

## Setup

You need Windows and [Python](https://www.python.org/downloads/) 3.10 or newer, installed with
"Add python.exe to PATH" ticked.

1. Click **Code > Download ZIP** on GitHub and unzip it, or clone the repository.
2. Double-click `setup.bat`. It creates a private Python environment, installs the libraries
   and downloads the official Stockfish 19 build (about 80 MB), checking its SHA-256 checksum.
3. Double-click `run.bat`.

## Use

1. Open a game or puzzle in your browser, on your main screen.
2. Press **Calibrate board** and drag a box around the whole 8x8 board.
3. The arrows appear and follow the position.

Calibrate again whenever you move, scroll or zoom the browser.

| Control | What it does |
| --- | --- |
| Puzzle mode | Picks up any new position, assuming the player at the bottom is to move |
| Bot strength | A limited level shows one arrow, the move a bot of about that rating would play |
| Look for brilliant sacrifices | Prefers a sound piece sacrifice when there is one |
| Think | Seconds the engine spends on each position |
| Arrows | How many moves to show, one to three |
| Resync | Rereads the board and sets whose turn it is |

## Build a standalone app

Run `setup.bat` once, then `build.bat`. The app is written to `dist\Chess Overlay` and includes
Python, the libraries and Stockfish. Keep that folder together: the `.exe` needs the files
beside it. Rebuilding replaces the folder, including the calibration saved in it.

## Troubleshooting

- **It can't read the position.** You may be using another piece style. Calibrate once from a
  game at the starting position. After that, it works from any position.
- **It can't follow the board.** Uncover the board, or press the **Resync** button for the side
  to move. If the browser moved, calibrate again.
- **Tracking is unreliable.** Turn off move animations. 3D and heavily textured pieces may be
  misread.
- **You want to see what it saw.** `overlay.log` lists the positions it read, and `lost.png` is a
  picture of the board area when it lost track. That picture can show whatever was on your
  screen, so check it before sharing it.

When joining a game partway through, it assumes castling is still allowed if the king and rook
are on their home squares, and ignores en passant for the first move.

## How it works

| File | Purpose |
| --- | --- |
| `overlay.py` | The panel, board selection and arrows |
| `vision.py` | Finds the board grid and recognises the pieces |
| `tracker.py` | Turns board readings into legal moves |
| `engine.py` | Runs Stockfish in the background |
| `brilliant.py` | Looks for sound sacrifices |
| `paths.py` | Finds files when run as a script or as the built app |

## Credits

Built with [Stockfish](https://stockfishchess.org/),
[python-chess](https://github.com/niklasf/python-chess),
[PyQt6](https://www.riverbankcomputing.com/software/pyqt/),
[mss](https://github.com/BoboTiG/python-mss) and [NumPy](https://numpy.org/).
Stockfish is downloaded during setup and is not part of this repository.

This project is not affiliated with Chess.com.
