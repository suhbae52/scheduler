# Restaurant Shift Scheduler

A desktop app that automatically generates optimized weekly restaurant schedules in under 60 seconds, handling 30+ employees, role requirements, individual availability, and competing fairness objectives simultaneously.

## The Problem

Manual restaurant scheduling is an NP-hard problem. A typical week involves 30+ employees across 14 shifts, each with their own availability windows, role-specific rules, and seniority expectations. Getting a schedule that's both valid and fair is effectively impossible to do optimally by hand.

## The Solution

This app models scheduling as a **Constraint Satisfaction Problem (CSP)** and solves it using Google's OR-Tools CP-SAT solver — the same class of solver used in large-scale logistics and operations research. Hard constraints ensure the schedule is always valid; soft constraints with tunable weights push it toward fairness.

## Tech Stack

- **PyQt6** — desktop UI with responsive background threading
- **Google OR-Tools (CP-SAT)** — constraint programming solver
- **ReportLab** — formatted PDF export
- **Subprocess isolation** — solver runs in a separate process to prevent UI freezing

## Hard Constraints (always enforced)

- Every shift staffed with exactly the required number of servers, runners, and hostesses
- Employees only scheduled on days and shifts they're available for
- Each employee works exactly their requested number of days
- At least one Head or Lead(Head) on every dinner shift
- At least one Lead on every lunch shift
- Head servers are restricted to dinner shifts only

## Soft Constraints (tunable via weighted objective function)

Beyond correctness, the scheduler optimizes for fairness across six configurable priorities — all adjustable from the UI without touching any code:

- **Lead Lunch Distribution** — spreads lead servers evenly across lunch shifts
- **Shift Balance** — keeps each employee's dinner/lunch ratio close to their ideal
- **Seniority Fairness** — senior staff get preference for dinner shifts
- **Seniority Balance** — equalizes average seniority across all shifts
- **Clopen Avoidance** — penalizes closing dinner followed by an opening lunch the next day
- **Gender Balance** — balances male/female ratio across server shifts

## Architecture

The app is split into three layers to keep the UI fully responsive during solving:

- **UI (PyQt6 main thread)** — handles all user interaction
  - **SchedulerThread (QThread)** — offloads the solver to a background thread
    - **solver_subprocess.py (separate Python process)** — runs the CP-SAT solver in full isolation, bypassing Python's GIL entirely

## Features

- **One-click schedule generation** — solves across all employees, roles, and availability in under 60 seconds
- Pre-solve diagnostics detect impossible schedules immediately and explain exactly why
- Post-processing automatically assigns special roles: Dinner (Head), Lunch (Lead), Dinner (Swing)
- Fully editable result table — manually adjust anything after generation
- Tunable optimization weights — dial in scheduling priorities from the UI
- Save/load schedules as JSON, export to formatted PDF
- Persistent session state — reopens exactly where you left off
- Color-coded roles and shift types throughout for quick readability

## Getting Started

```bash
pip install -r requirements.txt
python ui.py
```

## Screenshot
![Scheduler UI](scheduler_screenshot.png)

