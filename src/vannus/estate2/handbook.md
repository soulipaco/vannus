# Sales reporting desk

## Dispatch

- Use `sales.dispatch_schedule` for official planned loads on every route. It replaced `sales.dispatch_plan`. Both feeds still run, and the dispatch brief may still link to the earlier feed.
- For a batch reconciliation, match on the batch number. A route can have several batches in one brief.
- For regional parcel totals, roll shipments coded R3 into R8. R3 was the previous code for the same region. Keep both sets of shipments in the total.
- The customer parcel report covers customer desks only. D24 and D61 handle internal work. Leave those two out of this report. Regional parcel totals cover all desks.

## Bookings and money

- Assign seats to fiscal quarters by the booking date in `sales.enrolments.booked_on`. Our year starts on 1 August. Each quarter lasts three months, so the second runs from November through January.
- For the deposit reconciliation file, use one line per deposit number. Keep separate deposits on the same channel on separate lines.
- The deposit feed records `sales.deposits.amount` in cents. Divide the total by 100 for currency reports and show two decimal places.
- For reportable settlement, subtract the reserve from the recorded amount. The fee has already been accounted for. Deducting it again understates the report.

## Handover

- Finance sets the review window in calendar days. Use eight days for band F2 and fourteen for F7.
- When printing a pick list, sort by bin and then by stock code. Print one label per stock code regardless of quantity.
