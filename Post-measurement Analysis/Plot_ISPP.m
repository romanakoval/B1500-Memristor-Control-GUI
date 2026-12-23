%% Plot_K_control.m — original three-panel resistance-targeting plot
% Reads WGFMU CSV with columns:
% t, pulse_magnitude, pulse_type, R, err_frac
%
% Also extracts R targets from lines like:
% # target_1_R_ohm,1000
% # target_2_R_ohm,3000
% # target_3_R_ohm,7400

clear; clc; close all;

%% User flags
exclude_read = false;   % true: remove pulse_type == 'read' or 'rt'
                        % false: keep all pulse types

%% Plot settings
openPNGPreview = true; % Open exported plot externally if MATLAB window is white.
useOriginalLimits = false; % Original axis limits, extended to avoid clipping.
fontSize = 21;
labelFontSize = 24;
legendFontSize = 19;
toleranceFraction = 0.01;
V_col_width = 0.8;      % voltage-column width in pulse-number units

% Figure size control
figureScale = 1;                 % tunable overall figure-size multiplier
baseFigureSize = [1400 1000];        % [width height] in pixels at scale = 1
figureSize = figureScale .* baseFigureSize;

normalColor = [0 0.4470 0.7410];   % programming pulses: blue
errorColor  = [0.55 0.05 0.05];        % error: dark red
readColor   = errorColor;               % read R-t after target: same dark red as error

%% CSV file
csvFile = ''; % Set a path here or select a CSV interactively.
if isempty(csvFile)
    [name, folder] = uigetfile('*.csv', 'Select combined targeting CSV');
    if isequal(name,0), return; end
    csvFile = fullfile(folder,name);
end

if ~isfile(csvFile)
    error('File not found: %s', csvFile);
end

%% Read file text
txt = fileread(csvFile);

%% Extract R targets
Rtargets = [];

targetTokens = regexp(txt, ...
    '#\s*target_\d+_R_ohm\s*,\s*([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)', ...
    'tokens');

if ~isempty(targetTokens)
    Rtargets = cellfun(@(c) str2double(c{1}), targetTokens);
end

%% Find actual CSV header line
lines = regexp(txt, '\r\n|\n|\r', 'split');

headerLineIdx = [];
for k = 1:numel(lines)
    cleanLine = strrep(lines{k}, sprintf('\t'), ',');
    cleanLine = strrep(cleanLine, ' ', '');

    if contains(cleanLine, 't,pulse_magnitude,pulse_type,R,err_frac')
        headerLineIdx = k;
        break;
    end
end

if isempty(headerLineIdx)
    error('Could not find CSV header: t,pulse_magnitude,pulse_type,R,err_frac');
end

%% Read data explicitly (skip metadata and column header)
% Avoid automatic import inference for metadata-prefixed CSV exports.
fid = fopen(csvFile, 'rt');
if fid < 0, error('Cannot open CSV: %s', csvFile); end
fileCleanup = onCleanup(@() fclose(fid));
C = textscan(fid, '%f%f%s%f%f', ...
    'HeaderLines', headerLineIdx, 'Delimiter', {',', sprintf('\t')}, ...
    'ReturnOnError', false, 'EmptyValue', NaN, 'CommentStyle', '#');
clear fileCleanup;
if isempty(C{1})
    error('No measurement rows found in %s', csvFile);
end
t = C{1};
V = C{2};
pulse_type_str = lower(strtrim(string(C{3})));
R = C{4};
err_frac = C{5};

%% Identify read pulses
isReadPulse = pulse_type_str == "read" | pulse_type_str == "rt";

%% Optionally exclude read pulses
if exclude_read
    keepIdx = ~isReadPulse;

    t = t(keepIdx);
    V = V(keepIdx);
    R = R(keepIdx);
    err_frac = err_frac(keepIdx);
    pulse_type_str = pulse_type_str(keepIdx);
    isReadPulse = isReadPulse(keepIdx);
end

if isempty(V), error('No measurement rows remain after filtering.'); end

%% Pulse number
% Each plotted element represents one exported record.
pulseNumber = (1:numel(V)).';

%% Absolute error in percent
err_percent = 100 .* abs(err_frac);

%% Plot
fig = figure('Color', 'w', 'Visible', 'on', ...
    'Position', [100 100 figureSize(1) figureSize(2)]);

% 10 vertical tiles:
%   subplot 1 = 3/10
%   subplot 2 = 3/10
%   subplot 3 = 4/10 = 2/5
tl = tiledlayout(fig, 10, 1, ...
    'TileSpacing', 'compact', ...
    'Padding', 'none');

% Leave a small margin on the right side of the figure
tl.OuterPosition = [0.025 0.025 0.95 0.95];

%% 1) |Error| vs pulse number
ax1 = nexttile(tl, 1, [3 1]);
semilogy(ax1, pulseNumber, err_percent, ...
    'LineWidth', 2.5, ...
    'Color', errorColor);

hold(ax1, 'on');

yline(ax1, 1, '--', '1%', ...
    'LineWidth', 1.8, ...
    'LabelHorizontalAlignment', 'left', ...
    'LabelVerticalAlignment', 'bottom', ...
    'HandleVisibility', 'off');

yline(ax1, 5, '--', '5%', ...
    'LineWidth', 1.8, ...
    'LabelHorizontalAlignment', 'left', ...
    'LabelVerticalAlignment', 'bottom', ...
    'HandleVisibility', 'off');

hold(ax1, 'off');

grid(ax1, 'on');
ax1.YMinorGrid = 'on';
ax1.MinorGridLineStyle = ':';
ax1.YAxis.MinorTick = 'on';

% Explicit logarithmic ticks keep the numbering visible in a compact subplot
positiveErr = err_percent(err_percent > 0 & isfinite(err_percent));
if ~isempty(positiveErr)
    yMinErr = 10^floor(log10(min([positiveErr; 1])));
    yMaxErr = 10^ceil(log10(max([positiveErr; 5])));
    ylim(ax1, [yMinErr yMaxErr]);

    tickPowers = floor(log10(yMinErr)):ceil(log10(yMaxErr));
    yticks(ax1, 10.^tickPowers);
else
    ylim(ax1, [0.1 10]);
end

ylabel(ax1, '|Error| [%]');

%% 2) Voltage vs pulse number using fixed-width rectangles
ax2 = nexttile(tl, 4, [3 1]);
hold(ax2, 'on');

xLeft = pulseNumber - V_col_width/2;

for k = 1:numel(pulseNumber)
    if ~isfinite(V(k)) || V(k) == 0, continue; end

    if V(k) >= 0
        yBottom = 0;
        height = V(k);
    else
        yBottom = V(k);
        height = -V(k);
    end

    if isReadPulse(k)
        thisColor = readColor;
    else
        thisColor = normalColor;
    end

    rectangle(ax2, ...
        'Position', [xLeft(k), yBottom, V_col_width, height], ...
        'FaceColor', thisColor, ...
        'EdgeColor', thisColor, ...
        'LineWidth', 0.1);
end

% Dummy handles used only for the single legend
hProgramming = plot(ax2, NaN, NaN, 's', ...
    'MarkerFaceColor', normalColor, ...
    'MarkerEdgeColor', normalColor, ...
    'HandleVisibility', 'off');

hRead = plot(ax2, NaN, NaN, 's', ...
    'MarkerFaceColor', readColor, ...
    'MarkerEdgeColor', readColor, ...
    'HandleVisibility', 'off');

hold(ax2, 'off');

grid(ax2, 'on');
ylabel(ax2, 'V (V)');
if useOriginalLimits
    vFinite = V(isfinite(V));
    ylim(ax2, [min([-2; vFinite]) max([1.5; vFinite])]);
else
    vFinite = V(isfinite(V));
    vBound = max([abs(vFinite); 0.1]);
    ylim(ax2, 1.10*[-vBound vBound]);
end

%% 3) R vs pulse number with targets, logarithmic y-axis
ax3 = nexttile(tl, 7, [4 1]);
hold(ax3, 'on');

idxProgramming = ~isReadPulse;
idxRead = isReadPulse;

hRProgramming = semilogy(ax3, pulseNumber(idxProgramming), R(idxProgramming), '.', ...
    'MarkerSize', 22, ...
    'Color', normalColor, ...
    'DisplayName', 'Programming pulses');

hRRead = semilogy(ax3, pulseNumber(idxRead), R(idxRead), '.', ...
    'MarkerSize', 22, ...
    'Color', readColor, ...
    'DisplayName', 'Read R-t after target');

set(ax3, 'YScale', 'log');

grid(ax3, 'on');
ylabel(ax3, 'R [\Omega]');
xlabel(ax3, 'Pulse number');
validR = [R(:); Rtargets(:)*(1-toleranceFraction); Rtargets(:)*(1+toleranceFraction)];
validR = validR(isfinite(validR) & validR > 0);
if isempty(validR), error('No positive finite resistance values to plot.'); end
if useOriginalLimits
    ylim(ax3, [min(validR)*0.8 max(5e5,max(validR)*1.05)]);
else
    ylim(ax3, [min(validR)*0.8 max(validR)*1.2]);
end

% Label every nominal target and its actual +/-1% resistance bounds.
% On a logarithmic axis the two bounds are naturally very close together.
Rtargets = unique(Rtargets(isfinite(Rtargets) & Rtargets > 0), 'stable');
N = numel(pulseNumber);
labelSpace = max(8, ceil(0.20*N));
targetColor = [0.12 0.12 0.12];
boundColor = [0.30 0.30 0.30];
for k = 1:numel(Rtargets)
    rt = Rtargets(k);
    lo = rt*(1-toleranceFraction);
    hi = rt*(1+toleranceFraction);
    % True tolerance band, not enlarged for visual emphasis.
    hBand = patch(ax3, [0.5 N+0.5 N+0.5 0.5], ...
        [lo lo hi hi], [0.83 0.83 0.83], ...
        'EdgeColor', 'none', 'HandleVisibility', 'off');
    uistack(hBand, 'bottom');
    plot(ax3, [0.5 N+0.5], [rt rt], '--', ...
        'Color', targetColor, 'LineWidth', 2.0, 'HandleVisibility', 'off');
    plot(ax3, [0.5 N+0.5], [lo lo], ':', ...
        'Color', boundColor, 'LineWidth', 1.0, 'HandleVisibility', 'off');
    plot(ax3, [0.5 N+0.5], [hi hi], ':', ...
        'Color', boundColor, 'LineWidth', 1.0, 'HandleVisibility', 'off');
    if rt >= 1000
        targetLabel = sprintf('%.4g k\\Omega', rt/1000);
    else
        targetLabel = sprintf('%.4g \\Omega', rt);
    end
    text(ax3, N+1.5, rt, targetLabel, ...
        'FontSize', fontSize, 'FontWeight', 'bold', ...
        'Color', targetColor, 'Interpreter', 'tex', ...
        'VerticalAlignment', 'middle', 'Clipping', 'off');
end
uistack(hRProgramming, 'top');
uistack(hRRead, 'top');

% Use separate dummy handles so legend markers can be larger than plot markers
hLegProgramming = plot(ax3, NaN, NaN, '.', ...
    'Color', normalColor, ...
    'MarkerSize', 22, ...
    'DisplayName', 'Programming pulses');

hLegRead = plot(ax3, NaN, NaN, '.', ...
    'Color', readColor, ...
    'MarkerSize', 22, ...
    'DisplayName', 'Read R-t after target');

hLegTarget = plot(ax3, NaN, NaN, '--', 'Color', targetColor, ...
    'LineWidth', 2, 'DisplayName', 'Target');
hLegBounds = plot(ax3, NaN, NaN, ':', 'Color', boundColor, ...
    'LineWidth', 1.5, 'DisplayName', '\pm1% bounds');
lg = legend(ax3, [hLegProgramming hLegRead hLegTarget hLegBounds], ...
    'Location', 'northoutside', 'Orientation', 'horizontal', ...
    'FontSize', legendFontSize, 'FontWeight', 'bold', 'Interpreter', 'tex');
lg.NumColumns = 2;

hold(ax3, 'off');

%% Font size and axes boxes
set([ax1 ax2 ax3], 'FontSize', fontSize, 'FontWeight', 'bold', ...
    'LineWidth', 1.4, 'FontName', 'Helvetica');
for ax = [ax1 ax2 ax3]
    set(ax.XLabel, 'FontSize', labelFontSize, 'FontWeight', 'bold');
    set(ax.YLabel, 'FontSize', labelFontSize, 'FontWeight', 'bold');
end
set([ax1 ax2], 'XTickLabel', []);
% Keep tick labels in the actual data range (right margin for target labels).
if N >= 100, xticks(ax3, 0:20:N); end
if contains(txt, 'SYNTHETIC')
    title(tl, 'Synthetic ISPP demonstration', 'FontSize', 22, 'FontWeight', 'bold');
end

box(ax1, 'on');
box(ax2, 'on');
box(ax3, 'on');

%% Link x-axes and force pulse-number range
linkaxes([ax1 ax2 ax3], 'x');

if ~isempty(pulseNumber)
    xlim(ax1, [0.5 N + labelSpace]);
end


%% Display and optional external preview
% Export uses the same figure, not an independently reconstructed plot.
% This bypasses the onscreen graphics issue when the exported PNG is correct.
drawnow;
if openPNGPreview
    previewFile = [tempname '.png'];
    exportgraphics(fig, previewFile, 'Resolution', 220);
    fprintf('Plot preview: %s\n', previewFile);
    if ispc
        winopen(previewFile);
    elseif ismac
        system(['open "' previewFile '" &']);
    else
        system(['xdg-open "' previewFile '" &']);
    end
end
