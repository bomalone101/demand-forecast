#!/bin/bash
# Used by the power workflows. Saves new files in site/power, remakes the PDF if its figures changed, and says new=yes if anything did.
set -e
git config user.name forecast-bot
git config user.email forecast-bot@users.noreply.github.com
if python3 report_due.py; then
  { sudo apt-get install -y -q fonts-liberation && pip install -q matplotlib; } >/dev/null 2>&1 || true
  python3 report_due.py make || echo "::warning::The PDF could not be made"
fi
git add site/power
if git diff --cached --quiet; then echo "Nothing new"; [ "$GITHUB_EVENT_NAME" = workflow_dispatch ] && { python3 eirgrid.py || true; }; exit 0; fi
git commit -qm "$1 $(date +%F)"
for n in 1 2 3; do git pull -q --rebase origin main && git push -q origin HEAD:main && break; git rebase --abort 2>/dev/null || true; [ $n = 3 ] && exit 1; sleep 5; done
echo "new=yes" >> "$GITHUB_OUTPUT"
python3 eirgrid.py || true   # publishing replaces the whole site, so keep today's demand actuals current in the demand app
