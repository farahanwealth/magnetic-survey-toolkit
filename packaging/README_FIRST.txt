Magnetic Survey Toolkit (magsurvey) for Windows
================================================

An open-source application for importing, quality-controlling, correcting,
gridding, transforming and interpreting magnetic survey data. This is an alpha
release: check results before you rely on them.

Documentation, source code and issue tracker:
https://github.com/farahanwealth/magnetic-survey-toolkit


Starting it
-----------
1. Unzip the whole folder somewhere you can write to, for example Documents.
   Do not run it from inside the zip file.
2. Double-click  magsurvey-gui.exe
   The first start can take 10-30 seconds.

Windows may show "Windows protected your PC", because the program is not
signed with a paid code-signing certificate. Click "More info", then
"Run anyway". To check that the zip is the one published, compare its SHA-256
with the one on the release page:

    certutil -hashfile magsurvey-<version>-windows-x64.zip SHA256


Checking the installation
-------------------------
Open a terminal in this folder (in File Explorer, type cmd in the address bar)
and run:

    magsurvey.exe selftest

It runs a small processing chain on synthetic data and opens the interface off
screen. It should end with "7 of 7 checks passed."


The command line
----------------
magsurvey.exe is the command-line program:

    magsurvey.exe --help
    magsurvey.exe examples my_examples
    magsurvey.exe ops


Requirements
------------
64-bit Windows 10 or 11. 8 GB of memory is enough for most surveys; a survey of
tens of millions of records needs 16 GB.


Removing it
-----------
Delete this folder. Your projects are wherever you saved them. Preferences
(theme, recent projects) are kept in the Windows registry under
HKEY_CURRENT_USER\Software\magsurvey.


Licences
--------
magsurvey: BSD 3-Clause (LICENSE). The libraries built into the application are
listed, with their licences, in THIRD_PARTY_LICENSES.txt. Qt and PySide6 are
under the LGPL v3 and are shipped as separate, replaceable libraries in the
_internal folder; the LGPL v3 and GPL v3 texts are in the licenses folder.
