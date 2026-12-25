# Instructor dashboard

One page for the instructor (#25, proposal §8.1): how common each misconception is in each
assignment, and which students may need help.

## Using it

1. Choose an access code of at least 16 characters and put it in `.env`:

   ```bash
   python -c "import secrets; print('INSTRUCTOR_TOKEN=' + secrets.token_urlsafe(24))" >> .env
   docker compose up -d --build --wait
   ```

2. Open <http://localhost:5173/instructor.html> and enter the code.

Without a code, or with a shorter one, the dashboard is off. The browser tab remembers the code until
it is closed or **Sign out** is pressed. The page reads the results again every 30 seconds.

## Heatmap

One row for each misconception, the most common first. One column for each assignment, in the order
in which the course reached them, and one for the whole course.

- A cell is the share of **students**, not of detections: a student with ten detections counts once.
- It is measured against the students who worked on that assignment, which means that at least one
  event was recorded.
- Only confident detections count (`flagged`, see [pipeline.md](pipeline.md)).
- The colour has five fixed steps, so it means the same in every assignment. The numbers are in every
  cell.

## Students who may need help

A student is listed when one of these is true of the hints that are not resolved
([interventions.md](interventions.md)):

- one misconception is at **level 3 or higher**: it stayed after a question and a diagram
- **two or more** misconceptions are open

The most help comes first. **These limits are a starting point.** Nobody has tested whether they find
the students who later fail, so the page says that the list is not a grade or a prediction. They are
`RISK_LEVEL` and `RISK_LABELS` in `backend/app/dashboard.py`.

## Privacy

- The page and `GET /api/dashboard` give counts, participant codes, misconception names, help levels
  and times. They never give code, keystrokes or hint texts.
- Everything is counted from the tables on each request. A withdrawn session is gone at once, also
  from the number of students.
- The consent text now says what the instructor can see (version `2026-12d`). It is still a draft and
  needs approval.

## Limits

- With the default stub model the results show code patterns, not confirmed misconceptions. The page
  says so.
- There is one access code for all instructors, no accounts, no record of who looked, and no limit on
  wrong attempts. Use a random code, and HTTPS outside of a local computer.
- Whoever knows which student has which participant code can recognise the student. In a small class,
  even a count can point to one person.
- An open misconception stays open if the student never works in the editor again.
