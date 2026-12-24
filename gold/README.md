# Reference labels

`labels.yaml` holds the expected values for 24 policies: 20 from the four payers and 4 from Medicare.

## How the labels were made

1. Policies were chosen to cover all four payers, Medicare, both file formats and 10 of the 12 services.
2. Values were read from the coverage section of each source document. Procedure codes were read from the PDF with a different reader (`pdftotext`) from the one the pipeline uses.
3. A criterion the policy does not state is labelled `null`. Extracting anything for it counts as an error.
4. A number that measures something else is also `null`. Example: Aetna counts 12 months from weight plateau, while the others count from surgery.

## Status

The labels were drafted with an AI assistant and **have not yet been signed off by a team member**. To sign off a policy, open its source link, check each value and put your name in `reviewer`. The dashboard shows how many are signed off.

## Limits

- The extraction rules were tuned on these policies, and the labels were written after the first run was seen. Scores on new policies will be lower.
- Labels corrected on re-reading: three missed procedure codes in two Cigna policies, the policy number spacing in Cigna CPG 024, and the Aetna weight-plateau case above.
- `first_pass.yaml` keeps what the first run got wrong, so the before and after figures can be reproduced.

A fair next test is a set of policies the rules have never seen, labelled by two people.
