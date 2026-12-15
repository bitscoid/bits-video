"""Render drivers.

Each driver turns a timeline into frames or a video file. None of them contains
art: the episode's own code decides what a frame looks like. A driver only owns
mechanics (launch a browser, call a draw function, run a CLI) and the contract
that every frame is a pure function of `t`.
"""
