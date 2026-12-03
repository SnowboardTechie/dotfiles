---
name: mt-bachelor-conditions
description: >
  Use when Bryan asks about Mt. Bachelor: new snow, snow totals, base depth,
  opening day, or whether it is open. Reads the resort's own daily snow report
  from its agent-friendly API.
---

# Mt. Bachelor conditions

Mt. Bachelor publishes its daily snow report for agents as plain text:

    curl -sL --max-time 20 https://api.mtbachelor.com/api/v1/dor/agent-friendly/snow-reports

This is the answer source. Use it before anything else. The resort's web pages
render the report with JavaScript, so fetching them returns no numbers, and
SNOTEL or weather models are not the resort's report. (On 2026-12-03 an agent
answered from a SNOTEL gauge instead; Bryan pointed it at this API.)

## What it returns

- The report's title and publish time (Pacific), written by resort staff each
  morning.
- Measurements in inches: reported and overnight snow, base depth, and totals
  for 24 hours, 48 hours, 72 hours, 7 days, 30 days, the past month and the
  season.
- The written report: openings, delays, lift and terrain notes, uphill policy.

## Answering

- Lead with what was asked, in inches: overnight or 24-hour snow for "how much
  did it get", then base depth and the season total.
- Give the report's publish time. If it isn't today's, say how old it is.
- Pass on any opening, closure or delay from the written report.
- Spoken replies: the numbers in a sentence or two, no lists.

If the request fails or returns no report, say so and give the resort's snow
report page, https://www.mtbachelor.com/the-mountain/conditions-weather/snow-report/,
instead of substituting another source as if it were the resort's.
