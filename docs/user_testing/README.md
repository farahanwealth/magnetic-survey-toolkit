# User testing: facilitator guide

This kit tests one claim the project makes and has not yet shown: that **another
geophysics student can download magsurvey, understand it and use it** without help
from the people who built it. Automated tests cannot check that. Watching students
use the program can.

The kit has three parts:

| File | For | Use |
|---|---|---|
| this guide | you, the facilitator | preparation, the session script, the answer key, what to do with the results |
| [participant_sheet.md](participant_sheet.md) | the tester | print one per tester: survey notes, six tasks, four questions, a questionnaire |
| [observation_log.md](observation_log.md) | you | print one per tester and fill it in during the session |

## Who and how many

- **Three to five testers** for a first round. Each extra tester mostly finds
  problems the earlier ones already found; the number of new problems falls off
  quickly after about five (Nielsen & Landauer, 1993). Several small rounds, with
  fixes between them, find more than one large round.
- **Geophysics students who have not seen magsurvey.** Mix them: at least one who
  has used other potential-field software (Oasis montaj, for example) and one who
  has not. Do not test with people who watched it being built.
- **One tester at a time**, one facilitator. A second person taking notes helps but
  is not needed.

## Before the session

1. **Choose the version** and write it on every log. Test the newest release on
   the [Releases page](https://github.com/farahanwealth/magnetic-survey-toolkit/releases).
   One expected result changes with the version (task 5 in the answer key).
2. **Use the tester's own Windows laptop** if they agree. Installing on a machine
   that has never had magsurvey is part of the test. Otherwise use a computer where
   it has never been installed.
3. **Have the zip on a USB stick** in case the network is slow. Let the tester
   download it themselves if the network allows: that is task 1.
4. **Do a dry run** of all six tasks yourself on a clean machine, with this guide's
   answer key, a week before. If something in the key no longer matches the
   program, fix the key first.
5. **Print** the participant sheet and the observation log. Bring a watch or timer.
6. **Screen recording is optional** and needs the tester's permission. Windows has
   one built in (the Game Bar, Win+G). Delete recordings once your notes are done.

Plan **60 minutes**: 5 introduction, about 40 for the tasks, 10 for the questions
and questionnaire, 5 for an open talk at the end.

## The session

### Introduction (read it out, in your own words)

> Thank you for helping. We are testing the program, not you. If something is hard
> to find or to understand, that is the program's fault, and it is exactly what I
> need to know.
>
> Please think aloud while you work: say what you are looking for, what you expect
> to happen, and what surprises you.
>
> I will not help much, because I want to see where the program fails to help you.
> If you are stuck for a few minutes I will give you a hint.
>
> Your name will not appear anywhere: you will be "P1", "P2" and so on. You can stop
> at any time, for any reason.

### While they work

- **Do not teach the interface.** Do not point, and do not say "click Run".
- **Answer a question with a question:** "What would you expect?", "Where would you
  look for that?" Then note the question; it marks a problem.
- **Hints, by the clock:**
  - after **3 minutes** stuck: say where to look ("try the menus along the top");
  - after **5 minutes**: show them, and mark the task **H** (done with a hint);
  - after **10 minutes** on one task: move on, and mark it **F** (not done).
- **Write down what they say, word for word**, when they are confused or surprised.
  A quote such as "I don't know if this is the raw data or the corrected data" is
  worth more than a score.
- **Note scientific misunderstandings separately.** For example, a tester who thinks
  the anomaly map shows the total field, or that the blank strip is a bug. In a
  geophysics program, a wrong belief about the result is worse than a hard-to-find
  button.

### After the tasks

1. The four "In your own words" questions on the sheet. Let them write; do not
   correct them, even when they are wrong. Their answers show what the program
   taught them.
2. The questionnaire on the sheet: ten standard statements and three open questions.
3. Five minutes of open talk: "What did you expect it to do that it did not?",
   "Would you use it for coursework?"
4. Thank them.

## Answer key

What should happen in each task, and what to watch for. Testers do not see this.

### Task 1: download and start

- The zip `magsurvey-<version>-windows-x64.zip` is on the Releases page under
  *Assets*. They unzip the **whole folder** and start `magsurvey-gui.exe`.
- Windows SmartScreen warns, because the program is not code-signed: *More info*,
  then *Run anyway*.
- **Watch for:**
  - double-clicking the program inside the zip without extracting it. It then
    fails, because its libraries are still in the zip;
  - giving up at the SmartScreen warning;
  - not finding the zip among the *Assets*, or downloading the source code instead.

### Task 2: a project and the ground survey

- **Example files:** *File → Write example data files…*. It writes seven files.
  The two they need are `ground_survey_raw.csv` and `base_station.csv`.
- **Project:** *New project* on the start page, or *File → New project…*.
- **Ground survey:** *File → Import table (CSV/TXT/XYZ/GDB)…* (Ctrl+I), or drop the
  file on the window.
  - **Readable records:** 2,508, with 3 malformed records excluded.
  - **What the values are:** Total field.
  - **Coordinate system:** EPSG:32633.
  - **Time:** time of day, time zone Europe/Vienna, date column `Date`.
- **Base station:** Time = `DateTime`, values = `F_nT`, total field, format
  *date and time*, Europe/Vienna.
- **Watch for:**
  - importing `ground_survey_truth.csv` or another of the extra files;
  - whether they read the file's header lines, which state the CRS and the time zone;
  - whether they understand *What are the values?*;
  - whether they find the time zone.

### Task 3: from raw readings to an anomaly

- **Quality control** (optional here): *Dataset → Run quality-control checks…*,
  then *Apply QC flags*.
- **Diurnal correction:** *survey* = the ground survey (or its QC-edited copy),
  *base* = the base station.
  - It warns that some readings fall in a gap in the base-station record. Those
    readings stay uncorrected and blank.
- **Main field:** *Remove main field (IGRF-14)*, with *height reference* =
  `mean_sea_level`, because `Elev_m` is height above mean sea level.
- **Watch for:**
  - the two inputs of the diurnal correction swapped;
  - warnings closed without being read;
  - the height reference left at its default;
  - whether they can tell, afterwards, which dataset is the anomaly. The passport
    above the map and the dataset's chip both say it.

### Task 4: maps and an export

- **Grid:** *Gridding → Grid survey data*, minimum curvature. A cell of 2.5–5 m and a
  blanking distance of about 15 m suit this survey.
  - A blank strip appears where the base station had a gap: no data, so no values.
- **Reduction to the pole:** select the grid. The first suggestion is *Reduce to
  the pole*, with I ≈ 63.7° and D ≈ 5.0° filled in from the IGRF step.
- **GeoTIFF:** *File → Export selected dataset…* (Ctrl+E), or right-click the
  dataset and choose *Export…*, then GeoTIFF.
- **Watch for:**
  - a cell size far too small or too large;
  - whether they notice the suggestions panel;
  - whether they think the blank strip is an error;
  - whether they export the reduced-to-pole grid or another dataset.

### Task 5: the airborne survey

- **Import** `airborne_lines.xyz`. The importer reads the column names from the
  `/ X Y Z MAG FID` line and the `Line`/`Tie` tags.
  - **What the values are:** Anomaly.
  - **Coordinate system:** EPSG:32633.
- **Levelling:** *Corrections → Tie-line levelling*. The RMS crossover misfit is
  shown in the results window. **It depends on the version:**
  - **0.1.1:** the default holds the ties fixed, and the misfit falls from 3.7 to
    about 1.1 nT. With `network_robust` it falls to 0.2 nT.
  - **Later versions:** the default is `network_robust`, and it falls from 3.7 to
    about 0.2 nT.
- **Watch for:**
  - declaring the values as total field instead of anomaly;
  - whether they find the misfit numbers in the results window;
  - whether they understand that a lower misfit means the lines now agree where
    they cross.

### Task 6: the report

- *File → Processing report (HTML)…*.
- Corrections applied to a dataset: the passport above the map (✓ Diurnal,
  ✓ Main field), the *History* view (Ctrl+5), and the report.
- **Watch for:**
  - whether they can trace the reduced-to-pole grid back to the raw file.

### The four questions: what a good answer contains

1. **The anomaly map** shows the field of the local sources, after the daily
   variation and the Earth's main field have been removed. The raw readings are
   dominated by the main field (about 48,700 nT here).
2. **The blank strip:** the base station has no readings there, so the daily
   variation is unknown and the program does not invent values.
3. **Levelling** removed level differences between lines, which come from things
   such as imperfect diurnal correction or heading effects. The check is that the
   misfits at the crossovers fell, and that the line-parallel stripes are gone from
   a grid of the levelled data.
4. **Before using their own data,** they need at least: the coordinate system,
   the time zone of the clock, what the values are (total field or anomaly),
   whether there is a base station or observatory, the height reference of the
   elevations, and which lines are tie lines.

## Scoring the questionnaire

The ten statements are the System Usability Scale (Brooke, 1996), with "system"
replaced by "program" and "cumbersome" explained as "awkward", as is usual for
non-native English speakers (Finstad, 2006). Each answer is 1 (strongly disagree)
to 5 (strongly agree).

- For statements 1, 3, 5, 7 and 9: subtract 1 from the answer.
- For statements 2, 4, 6, 8 and 10: subtract the answer from 5.
- Add the ten numbers and multiply by 2.5. The score runs from 0 to 100.

Across many published studies the average score is about 68 (Sauro, 2011). With
three to five testers the mean is a rough guide only. The list of problems you
observed matters more than the number.

## After the sessions

1. **List every problem** you observed, one line each: what happened, in which
   task, and how many testers it happened to.
2. **Rate each problem** from 0 to 4 (after Nielsen, 1994):

   | Rating | Meaning |
   |---|---|
   | 0 | not a usability problem |
   | 1 | cosmetic: fix if there is time |
   | 2 | minor: slows people down |
   | 3 | major: some testers could not continue without help, **or** a tester came away believing something wrong about the result |
   | 4 | blocks the task: fix before the next release |

3. **Open a GitHub issue** for each problem rated 2 or higher, with the label
   `usability`. Use the tester codes (P1, P2…), never names. Include the quote if
   there is one.
4. **Fix them** in order of rating, then of how many testers hit them.
5. **Test again** with new testers. The next round checks whether the fixes worked,
   and finds the problems the first round's problems were hiding.

## Privacy and ethics

- Taking part is voluntary, and testers can stop at any time.
- Keep names out of every note, issue and file. Use P1, P2, …
- Delete recordings once your notes are written.
- If you want to publish the results beyond this repository, for example in a
  thesis or a paper, ask your department first whether you need ethics approval.

## References

- Brooke, J. (1996). SUS: A "quick and dirty" usability scale. In P. W. Jordan,
  B. Thomas, B. A. Weerdmeester & I. L. McClelland (Eds.), *Usability Evaluation in
  Industry* (pp. 189–194). Taylor & Francis.
- Finstad, K. (2006). The System Usability Scale and non-native English speakers.
  *Journal of Usability Studies*, 1(4), 185–188.
- Nielsen, J. (1994). *Severity ratings for usability problems*. Nielsen Norman
  Group. <https://www.nngroup.com/articles/how-to-rate-the-severity-of-usability-problems/>
- Nielsen, J., & Landauer, T. K. (1993). A mathematical model of the finding of
  usability problems. *Proceedings of the INTERACT '93 and CHI '93 Conference on
  Human Factors in Computing Systems*, 206–213.
- Sauro, J. (2011). *A Practical Guide to the System Usability Scale*. Measuring
  Usability LLC.
