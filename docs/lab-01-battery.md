# Lab 1 — Can a fresh cell predict runtime?

Test how well one discharge predicts the time to a voltage cutoff. Decide when a cell’s previous performance is a useful guide. **30 minutes**

## Starting point

Use a fresh Studio session, a folder for your files, paper and a calculator. You’ll need percentages and the conversion from minutes to seconds. All readings come from the bundled NASA Ames *Randomized Battery Usage Data Set*, Part 2. You can replay the recordings offline without a battery or test equipment.

NASA measured a fully charged lithium-ion cell called RW3 at about 1.00 A. Studio uses that first discharge, **RW3 step 3**, as the fixed prediction. In every test, runtime starts at the first loaded sample and ends when the voltage first reaches 3.20 V. The other discharges were kept out of the prediction.

## Predict

Before reading the results, rank three tests from smallest to largest expected runtime error. They are an initial repeat, the same cell after 50 random-walk cycles, and another cell called RW4. Which will be within **2% of measured runtime**? Give one reason. This tolerance is a classroom criterion.

## Procedure

1. Open **Measured battery**. In **NASA run**, choose **Initial repeat · RW3 step 5**. Open **The two recordings** below the plot and check the baseline name. Write down the predicted cutoff in minutes.
2. Fill the RW3 step 5 row of the Record table at the end of this sheet, on paper or in your own copy. Take the first readings from above the plot, and the mean residual and peak absolute error from **The two recordings**. Both cutoff error and voltage residual use prediction minus measurement. A positive timing error means the prediction promised extra time.
3. Choose **After 50 cycles · RW3 step 945**. Fill the RW3 step 945 row. Compare the lower plot near the beginning and the end. From **The two recordings**, note the cell sensor temperature range for this run and the repeat.
4. Choose **Export run data…** and save this comparison as `rw3-945.json`. Then select **Another cell · RW4 step 3** and fill the RW4 step 3 row.
5. Calculate each signed percentage as **100 × cutoff error in seconds ÷ (60 × measured minutes)**. Use the displayed error in seconds because the minutes are rounded. Mark each absolute error of 2% or less as a pass.
6. Under **Use your own data**, choose **Open run…** and reopen `rw3-945.json`. Check the measured run name and the cutoff error against your RW3 step 945 row.

## Record

Predicted cutoff for all three tests (min) ______

Cell sensor ranges (°C) for the initial repeat ______ and after cycling ______

| Test | Measured (min) | Error (s) | Error (%) | RMSE (mV) | Mean residual (mV) | Peak absolute error (mV) |
| --- | --- | --- | --- | --- | --- | --- |
| RW3 step 5 | | | | | | |
| RW3 step 945 | | | | | | |
| RW4 step 3 | | | | | | |

Studio joins adjacent voltage samples with straight lines and compares the traces only while both are available. The root mean square error (RMSE) weights the squared voltage residual by elapsed time. A large error late in the run can coexist with a small average.

## What to submit

Submit your prediction, completed table with pass decisions and `rw3-945.json`. In a short paragraph, explain how the shape of the residual relates to cutoff timing. Compare the two sensor ranges and propose a controlled repeat that would help separate cycling from temperature. How far would you trust this test for a pack of several cells?

## Marking

| Evidence | Points |
| --- | ---: |
| Prediction with a reason, made before inspecting results | 1 |
| Fixed baseline, three complete rows and a replayable comparison | 3 |
| Signed percentage calculation and three decisions | 2 |
| Residual shape and direction of the timing error | 2 |
| Temperature evidence, controlled repeat and limit on transfer to a pack | 2 |
| Total | 10 |

[All five labs](university-labs.md)
