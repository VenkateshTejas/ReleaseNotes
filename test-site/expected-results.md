# What the tool should find

Use this to check the release notes for each test release. The numbers come from running the tool's
own collection code on the sample tickets in `src/relnotes/demo_data/`.

| | Booking 3.2.0 | Payments 1.8.0 | Mobile 5.1.0 |
| --- | --- | --- | --- |
| Tickets in the project | 50 | 50 | 50 |
| Linked to the release | 15 | 15 | 15 |
| In the team version | 16 | 15 | 15 |
| Used for the customer version | 14 | 13 | 13 |
| Shown as left out | 3 | 4 | 3 |

The team count isn't always 15. Linked tickets that aren't finished are left out, and finished child
tickets are added even when only their parent is linked to the release.

## Booking 3.2.0

- **Added through a parent:** BOOK-28 Tell staff when a client moves an appointment, BOOK-49 Free the
  time when an outside event is deleted
- **Team version only:** BOOK-44 Move reminder jobs to the new queue, BOOK-48 Replace the email
  provider keys
- **Left out:** BOOK-25 Show staff photos on the booking page (in progress), BOOK-15 Show the
  rescheduling history on an appointment (to do), BOOK-17 Let clients reschedule a group booking
  (in 3.3.0)

## Payments 1.8.0

- **Added through a parent:** PAY-48 Ask a manager to approve large refunds, PAY-50 Ask before saving
  a card
- **Team version only:** PAY-13 Send test payments through the new gateway, PAY-38 Keep gateway
  responses for 90 days. Neither has the `internal-only` label. They are internal because their
  parent is.
- **Left out:** PAY-2 Move to the new payment gateway (in progress), PAY-30 Monthly statement as a PDF
  (to do), PAY-31 Send live payments through the new gateway (to do), PAY-32 Refund to a gift card
  (in 1.9.0)

## Mobile 5.1.0

- **Added through a parent:** MOB-24 Show when the app is offline
- **Team version only:** MOB-12 Sign Android builds with the new certificate, MOB-16 Remove the old
  analytics library
- **Left out:** MOB-25 Home screen widget for the next appointment (in progress), MOB-19 Take payments
  offline (in 5.2.0), MOB-50 Turn off fingerprint sign-in from the website (to do)

## Confluence pages

Each release should use two pages in the team version and one in the customer version. The rollout and
certificate pages are linked only from internal tickets, so they should never affect what customers
see.
