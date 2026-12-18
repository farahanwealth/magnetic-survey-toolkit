# magsurvey user test: participant sheet

Tester code: **P____**  Date: ____________

Thank you for helping. We are testing the **program**, not you. If something is hard,
that is what we need to find out.

- Please **think aloud**: say what you are looking for, what you expect, and what
  surprises you.
- Use the program the way you would on your own. There is no time limit for a task;
  the facilitator will move you on if needed.
- You may stop at any time.

## Survey notes

You are processing two magnetic surveys. Their data files are **example files that
the program can write for you**; the numbers in them are synthetic (computed, not
measured). Treat them as you would real field data.

**Ground survey**

- `ground_survey_raw.csv`: readings of the total magnetic field, in nT, along
  survey lines.
- Coordinates: WGS 84 / UTM zone 33N (EPSG:32633).
- Times: local clock time in Vienna. The date is in the `Date` column.
- `Elev_m`: the sensor's height above mean sea level, in metres.
- `base_station.csv`: total-field readings at a fixed base station, recorded at
  the same time with the same clock. Each row has its date and time.

**Airborne survey**

- `airborne_lines.xyz`: total-field **anomaly** in nT: the main field has already
  been removed.
- Coordinates: WGS 84 / UTM zone 33N (EPSG:32633).
- Tie lines are marked `Tie` in the file; traverse lines are marked `Line`.

## Tasks

Tick when done. Write anything you want to remember in the margin.

**Task 1.** Download magsurvey for Windows from its Releases page:
<https://github.com/farahanwealth/magnetic-survey-toolkit/releases>. Get it running.
☐

**Task 2.** Start a new project. Bring in the ground survey and its base-station
readings. ☐

**Task 3.** Turn the ground survey's raw readings into a **total-field anomaly**:
correct them for the daily variation of the field, and remove the Earth's main
field. ☐

**Task 4.** Make a map (a grid) of the anomaly and a map **reduced to the pole**.
Save the reduced-to-pole map as a GeoTIFF file. ☐

**Task 5.** Bring in the airborne survey. Remove the level differences between its
lines using the tie lines. Write down how much the misfit at the line crossings
changed:

before: __________ nT  after: __________ nT ☐

**Task 6.** Produce a processing report as a web page (HTML). Find out which
corrections were applied to your reduced-to-pole map. ☐

## In your own words

There are no wrong answers here: we want to see what the program made clear and
what it did not.

1. What does your anomaly map show that the raw readings did not?

   <br><br><br>

2. Part of the ground-survey grid is blank. Why do you think the program left it
   blank instead of filling it?

   <br><br><br>

3. What did levelling change in the airborne data? How could you tell that it
   worked?

   <br><br><br>

4. Before using this program on your own field data, what would you need to know
   about that data? List as many things as you can.

   <br><br><br>

## Questionnaire

For each statement, circle how much you agree: **1** = strongly disagree,
**5** = strongly agree. Answer quickly; your first reaction is what we want.

| # | Statement | | | | | |
|---|---|---|---|---|---|---|
| 1 | I think that I would like to use this program frequently. | 1 | 2 | 3 | 4 | 5 |
| 2 | I found the program unnecessarily complex. | 1 | 2 | 3 | 4 | 5 |
| 3 | I thought the program was easy to use. | 1 | 2 | 3 | 4 | 5 |
| 4 | I think that I would need the support of a technical person to be able to use this program. | 1 | 2 | 3 | 4 | 5 |
| 5 | I found the various functions in this program were well integrated. | 1 | 2 | 3 | 4 | 5 |
| 6 | I thought there was too much inconsistency in this program. | 1 | 2 | 3 | 4 | 5 |
| 7 | I would imagine that most people would learn to use this program very quickly. | 1 | 2 | 3 | 4 | 5 |
| 8 | I found the program very cumbersome (awkward) to use. | 1 | 2 | 3 | 4 | 5 |
| 9 | I felt very confident using the program. | 1 | 2 | 3 | 4 | 5 |
| 10 | I needed to learn a lot of things before I could get going with this program. | 1 | 2 | 3 | 4 | 5 |

**What was the most confusing moment?**

<br><br><br>

**If you could change one thing first, what would it be?**

<br><br><br>

**Would you use this program for a course assignment or a project? Why, or why not?**

<br><br><br>

Thank you.
