function x8_voltage(samples_csv, points_csv, summary_csv)
%X8_VOLTAGE Predict the Skywalker X8's battery voltage from its measured current.
%   X8_VOLTAGE(SAMPLES_CSV, POINTS_CSV, SUMMARY_CSV) reads Studio's registered table
%   x8-2023-voltage.csv (split, clip, time_s, current_a, voltage_v), 40 samples a second.
%   It writes one row per sample of the validation clips to POINTS_CSV, and the fitted
%   resistance, the counts, bias and RMSE to SUMMARY_CSV.
%
%   Within each training clip, subtract the clip's mean current and mean voltage. The
%   resistance R is minus the pooled least-squares slope of those voltage deviations
%   against the current deviations. On each validation clip, V0 and I0 are the means of
%   the first second, which is the reference and is not scored. The rest is predicted as
%   V0 - R (I - I0) from the measured current I, and compared with holding V0.
%
%   Core MATLAB functions only, so that MATLAB and GNU Octave can both run it.
%   Data: B. Løw-Hansen and R. Hann, System identification campaign - Skywalker X8 UAV,
%   DataverseNO, 2024, doi:10.18710/U4TLYV, CC0 1.0
%   (https://creativecommons.org/publicdomain/zero/1.0/). Studio selected the electrical
%   channels and resampled them to 40 Hz (docs/measurement-checks.md). See docs/benchmarks.md.

first = 40;  % samples in the first second
[split, clip, time, current, voltage] = read_table(samples_csv);
starts = find([true; ~strcmp(clip(2:end), clip(1:end - 1))]);
stops = [starts(2:end) - 1; numel(clip)];
names = clip(starts);
if numel(unique(names)) ~= numel(names)
    error('x8_voltage:clips', 'A clip appears in two places');
end
training = false(numel(starts), 1);
for c = 1:numel(starts)
    rows = starts(c):stops(c);
    % GNU Octave's textscan can read a decimal one unit in its last place away from the
    % nearest double, so the time axis is checked to 1e-9 s rather than exactly.
    if ~all(strcmp(split(rows), split{starts(c)})) || ...
            ~any(strcmp(split{starts(c)}, {'training', 'validation'})) || ...
            any(abs(time(rows) - (0:numel(rows) - 1)' / first) > 1e-9)
        error('x8_voltage:clip', 'Unexpected split or time axis in %s', names{c});
    end
    training(c) = strcmp(split{starts(c)}, 'training');
end

% The fit: deviations from each training clip's own means
deviation_current = zeros(0, 1);
deviation_voltage = zeros(0, 1);
for c = find(training)'
    rows = starts(c):stops(c);
    deviation_current = [deviation_current; current(rows) - mean(current(rows))];
    deviation_voltage = [deviation_voltage; voltage(rows) - mean(voltage(rows))];
end
resistance = -sum(deviation_current .* deviation_voltage) / sum(deviation_current .^ 2);

% The withheld clips
validation = find(~training);
errors = zeros(0, 1);
clip_rmse = zeros(numel(starts), 1);
constant_rmse = zeros(numel(starts), 1);
fid = open_output(points_csv);
fprintf(fid, 'key,predicted_v,reason\n');
for c = validation'
    rows = starts(c):stops(c);
    if numel(rows) <= first
        fclose(fid);
        error('x8_voltage:short', '%s is not longer than one second', names{c});
    end
    i0 = mean(current(rows(1:first)));
    v0 = mean(voltage(rows(1:first)));
    predicted = v0 - resistance * (current(rows) - i0);
    for n = 1:numel(rows)
        if n <= first
            fprintf(fid, '%s:%d,,reference\n', names{c}, n);
        else
            fprintf(fid, '%s:%d,%s,\n', names{c}, n, number(predicted(n)));
        end
    end
    scored = rows(first + 1:end);
    clip_errors = predicted(first + 1:end) - voltage(scored);
    constant_errors = v0 - voltage(scored);
    errors = [errors; clip_errors];
    clip_rmse(c) = sqrt(mean(clip_errors .^ 2));
    constant_rmse(c) = sqrt(mean(constant_errors .^ 2));
end
fclose(fid);

fid = open_output(summary_csv);
fprintf(fid, 'quantity,value\n');
fprintf(fid, 'interpreter,%s %s\n', interpreter(), version());
fprintf(fid, 'resistance_ohm,%s\n', number(resistance));
fprintf(fid, 'training_clips,%d\n', sum(training));
fprintf(fid, 'validation_clips,%d\n', numel(validation));
fprintf(fid, 'scored,%d\n', numel(errors));
fprintf(fid, 'bias_v,%s\n', number(mean(errors)));
fprintf(fid, 'rmse_v,%s\n', number(sqrt(mean(errors .^ 2))));
for c = validation'
    fprintf(fid, 'rmse_v:%s,%s\n', names{c}, number(clip_rmse(c)));
    fprintf(fid, 'constant_rmse_v:%s,%s\n', names{c}, number(constant_rmse(c)));
end
fclose(fid);
end

function [split, clip, time, current, voltage] = read_table(path)
fid = fopen(path, 'r');
if fid < 0
    error('x8_voltage:input', 'Cannot read %s', path);
end
header = strtrim(fgetl(fid));
if ~strcmp(header, 'split,clip,time_s,current_a,voltage_v')
    fclose(fid);
    error('x8_voltage:columns', '%s has unexpected columns', path);
end
columns = textscan(fid, '%s %s %f %f %f', 'Delimiter', ',');
fclose(fid);
split = columns{1};
clip = columns{2};
time = columns{3};
current = columns{4};
voltage = columns{5};
end

function fid = open_output(path)
fid = fopen(path, 'w');
if fid < 0
    error('x8_voltage:output', 'Cannot write %s', path);
end
end

function text = number(value)
if isnan(value)
    text = '';
else
    text = sprintf('%.17g', value);
end
end

function name = interpreter()
if exist('OCTAVE_VERSION', 'builtin')
    name = 'GNU Octave';
else
    name = 'MATLAB';
end
end
