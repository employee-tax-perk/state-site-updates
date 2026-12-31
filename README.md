# State site updates

The [State Payroll Setup](https://state-payroll-setup.github.io) page reads `updates.json` from here to show which states' payroll tax sign-up sites are closed right now, and which ones opened again.

`check.py` opens each state's sign-up page every couple of hours on workdays (see `.github/workflows/check.yml`). One bad load changes nothing. After two bad checks in a row, at least 75 minutes apart, a site is listed as not working. It's listed as closed when the state says so in its own notice, or when it has been down for most of a day. Some states block automatic checks. Those are listed under `skip`.

Everything here comes from the states' own public pages. There is no client information in this repository.

**To change the wording for a closing,** edit its entry in `notes.json`. The next check picks it up. `t` says what happened, `w` how to open a new account for now, and `p` what to do about reports and payments. `l` is the link to the state's own notice, and `c` set to 1 means that link backs up what the entry says.

**To run a check now,** open the Actions tab, pick "Check the state sites" and press "Run workflow."
