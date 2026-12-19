function cyclone_drive(tunnel_csv, flight_csv, points_csv, summary_csv)
%CYCLONE_DRIVE Predict the Cyclone's right ESC input power from its wind-tunnel map.
%   CYCLONE_DRIVE(TUNNEL_CSV, FLIGHT_CSV, POINTS_CSV, SUMMARY_CSV) reads Studio's registered
%   tables cyclone_tunnel.csv and cyclone_flight.csv (start_s, airspeed_m_s, rpm,
%   esc_input_w). It writes one row per flight second to POINTS_CSV and the counts, bias
%   and RMSE to SUMMARY_CSV.
%
%   At each tunnel airspeed, interp1 interpolates input power linearly in rpm. The powers
%   on the two tunnel airspeeds around the flight airspeed are then interpolated linearly
%   in airspeed. A second on a tunnel airspeed uses that airspeed alone. An airspeed
%   outside the tunnel airspeeds, or an rpm outside a strip that is needed, gives no
%   prediction: interp1 returns NaN outside its data. The column extrapolated_w repeats
%   the calculation with interp1's 'extrap' option and none of these rules, as a probe.
%
%   Core MATLAB functions only, so that MATLAB and GNU Octave can both run it.
%   Data (c) 2025 E. Ntouros, P. Kelley and E. Smeur, TU Delft, CC BY 4.0
%   (https://creativecommons.org/licenses/by/4.0/), doi:10.4121/8bcecbac-5478-4595-b629-4378feac6dcb.
%   Studio selected and averaged the recordings (docs/cyclone.md). See docs/benchmarks.md.

tunnel = read_table(tunnel_csv);
flight = read_table(flight_csv);
speeds = unique(tunnel(:, 2));
power = zeros(numel(speeds), 1);
extrapolated = zeros(numel(speeds), 1);
predicted = zeros(size(flight, 1), 1);
reason = cell(size(flight, 1), 1);
probe = zeros(size(flight, 1), 1);
for k = 1:size(flight, 1)
    airspeed = flight(k, 2);
    rpm = flight(k, 3);
    for s = 1:numel(speeds)
        strip = sortrows(tunnel(tunnel(:, 2) == speeds(s), :), 3);
        power(s) = interp1(strip(:, 3), strip(:, 4), rpm);
        extrapolated(s) = interp1(strip(:, 3), strip(:, 4), rpm, 'linear', 'extrap');
    end
    probe(k) = interp1(speeds, extrapolated, airspeed, 'linear', 'extrap');
    if airspeed < speeds(1) || airspeed > speeds(end)
        predicted(k) = NaN;
        reason{k} = 'airspeed';
    else
        exact = find(speeds == airspeed);
        if isempty(exact)
            low = find(speeds < airspeed, 1, 'last');
            predicted(k) = interp1(speeds(low:low + 1), power(low:low + 1), airspeed);
        else
            predicted(k) = power(exact);
        end
        if isnan(predicted(k))
            reason{k} = 'rpm';
        else
            reason{k} = '';
        end
    end
end

scored = ~isnan(predicted);
errors = predicted(scored) - flight(scored, 4);
fid = open_output(points_csv);
fprintf(fid, 'start_s,predicted_w,exclusion,extrapolated_w\n');
for k = 1:size(flight, 1)
    fprintf(fid, '%d,%s,%s,%s\n', flight(k, 1), number(predicted(k)), reason{k}, number(probe(k)));
end
fclose(fid);
fid = open_output(summary_csv);
fprintf(fid, 'quantity,value\n');
fprintf(fid, 'interpreter,%s %s\n', interpreter(), version());
fprintf(fid, 'seconds,%d\n', size(flight, 1));
fprintf(fid, 'supported,%d\n', sum(scored));
fprintf(fid, 'rejected_airspeed,%d\n', sum(strcmp(reason, 'airspeed')));
fprintf(fid, 'rejected_rpm,%d\n', sum(strcmp(reason, 'rpm')));
fprintf(fid, 'mean_measured_w,%s\n', number(mean(flight(scored, 4))));
fprintf(fid, 'bias_w,%s\n', number(mean(errors)));
fprintf(fid, 'rmse_w,%s\n', number(sqrt(mean(errors .^ 2))));
fclose(fid);
end

function data = read_table(path)
fid = fopen(path, 'r');
if fid < 0
    error('cyclone_drive:input', 'Cannot read %s', path);
end
header = strtrim(fgetl(fid));
if ~strcmp(header, 'start_s,airspeed_m_s,rpm,esc_input_w')
    fclose(fid);
    error('cyclone_drive:columns', '%s has unexpected columns', path);
end
columns = textscan(fid, '%f %f %f %f', 'Delimiter', ',');
fclose(fid);
data = [columns{:}];
end

function fid = open_output(path)
fid = fopen(path, 'w');
if fid < 0
    error('cyclone_drive:output', 'Cannot write %s', path);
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
