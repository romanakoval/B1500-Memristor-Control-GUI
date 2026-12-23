%% Plot R(t) for multiple raw R-t files + sigma vs mean R + per-state histograms
clear; clc; close all;

%% ================= USER FLAGS =================
plotInKOhm = false;             % false = plot Resistance and std in Ohm

inputFormat = "new";            % "new" or "old"
                                % new: header-based format, e.g. time_s, R_ohm, I_meas, V_force
                                % old: columns are V1, Time, I1, R

% Target tolerance band in percent.
% Figure 1: draws thin black dashed lines at target R*(1 +/- tolerance).
% Figure 5: draws shaded region around y = x for +/- tolerance.
targetTolerancePercent = 5;    % e.g. 10 means +/-10%

fitModel = "linear_offset";         % "constant_CV", "linear_offset", or "power_law"
                                % constant_CV:   sigma_R = alpha * <R>
                                % linear_offset: sigma_R = alpha * <R> + b
                                % power_law:     sigma_R = A * <R>^beta

useLogXDistribution = true;     % false = linear x-axis, true = log x-axis for histogram

nHistBins = 80;                 % number of bins per R-state histogram

normalizeHistogramCounts = true; % true = each histogram peak normalized to 1

useDistributionXLimits = false;  % true = manually limit histogram x-axis
distributionXLimits = [400 1e8];    % limits in Ohm

% ===== Figure 1 R(t) y-axis limits =====
useRtYLimits = false;          % true = manually set Figure 1 y-limits
RtYLimits = [2e3 270e3];    % in Ohm


% Exclude resistance levels after sorting LOW -> HIGH.
% Example: excludeLevelsLowToHigh = [3]; excludes the 3rd lowest mean-R state.
% Example: excludeLevelsLowToHigh = [1 3 5]; excludes multiple states.
excludeLevelsLowToHigh = [];

% Larger legend-only marker for Figure 1. Plot markers stay unchanged.
legendMarkerSizeFig1 = 18;

exportStats = true;
exportFile = 'resistance_statistics.csv';

% ===== AUTO-SAVE FIGURES =====
autoSaveFigures = true;
figureSaveDPI = 300;
saveFigurePNG = true;      % save picture files
saveFigureFIG = true;      % also save editable MATLAB .fig files
useTitleAsFigureFileName = true;

scriptFolder = fileparts(mfilename('fullpath'));
addpath(fullfile(scriptFolder, 'helpers'));

set(groot, ...
    'defaultFigureUnits', 'centimeters', ...
    'defaultFigurePosition', [2 2 15 11], ...
    'defaultAxesFontName', 'Arial', ...
    'defaultAxesFontSize', 13, ...
    'defaultAxesLineWidth', 0.8, ...
    'defaultLineLineWidth', 1.5, ...
    'defaultAxesBox', 'on', ...
    'defaultAxesTickDir', 'out');


%% ================= UNIT SETUP =================
% Resistance data are stored/read in Ohm. With plotInKOhm = false,
% all plotted R and sigma_R values remain in Ohm.
if plotInKOhm
    Rscale = 1e3;
    Runit = 'k\Omega';
else
    Rscale = 1;
    Runit = '\Omega';
end

targetToleranceFrac = targetTolerancePercent / 100;
if targetToleranceFrac < 0
    error('targetTolerancePercent must be non-negative.');
end

%% ================= INPUT FILE LIST =================
% Set fileList manually or select any R-t CSV files, regardless of filename.
fileList = {}; % e.g. {'C:/data/device/state1.csv', 'C:/data/device/state2.csv'}
if isempty(fileList)
    [names, dataFolder] = uigetfile('*.csv', 'Select R-t CSV file(s)', 'MultiSelect', 'on');
    if isequal(names,0), return; end
    if ischar(names), names = {names}; end
    fileList = cellfun(@(n) fullfile(dataFolder,n), names, 'UniformOutput', false);
else
    dataFolder = fileparts(fileList{1});
    if isempty(dataFolder), dataFolder = pwd; end
end
fileList = fileList(:);
exportFile = fullfile(dataFolder, exportFile);

% Figures are saved into one of two folders inside the current folder:
%   1) Figures_power_law                 when fitModel = "power_law"
%   2) Figures_constantCV_linearOffset   when fitModel = "constant_CV" or "linear_offset"
switch fitModel
    case "power_law"
        figureOutputFolder = fullfile(dataFolder, 'Figures_power_law');
    case {"constant_CV", "linear_offset"}
        figureOutputFolder = fullfile(dataFolder, 'Figures_constantCV_linearOffset');
    otherwise
        error('Unknown fitModel. Use "constant_CV", "linear_offset", or "power_law".');
end

if autoSaveFigures && ~isfolder(figureOutputFolder)
    mkdir(figureOutputFolder);
end

% Store figure-save settings, including the output folder.
if autoSaveFigures
    setupAutoFigureSave_v1_alt(figureSaveDPI, useTitleAsFigureFileName, ...
        figureOutputFolder, saveFigurePNG, saveFigureFIG);
end


nFiles = numel(fileList);

if nFiles == 0
    error('No files found. Check file pattern or manually define fileList.');
end

%% ================= PREALLOCATE =================
R_mean   = nan(nFiles,1);
R_median = nan(nFiles,1);
R_std    = nan(nFiles,1);
R_min    = nan(nFiles,1);
R_max    = nan(nFiles,1);
R_range  = nan(nFiles,1);
R_rms    = nan(nFiles,1);
R_cv     = nan(nFiles,1);
R_n      = nan(nFiles,1);
R_target = nan(nFiles,1);   % nominal target resistance from filename or header, in Ohm

R_all = cell(nFiles,1);
t_all = cell(nFiles,1);

%% ================= READ ALL FILES FIRST =================
for k = 1:nFiles
    fname = fileList{k};

    try
        [t, R] = readRtRawFile(fname, inputFormat);
    catch ME
        warning('Skipping %s: could not read R-t data: %s', fname, ME.message);
        continue;
    end

    %% Clean data
    valid = isfinite(t) & isfinite(R) & R > 0;
    t = t(valid);
    R = R(valid);

    if isempty(R)
        warning('Skipping %s: no valid R data.', fname);
        continue;
    end

    R_all{k} = R;
    t_all{k} = t;

    %% Statistics per file
    R_mean(k)   = mean(R, 'omitnan');
    R_median(k) = median(R, 'omitnan');
    R_std(k)    = std(R, 0, 'omitnan');
    R_min(k)    = min(R);
    R_max(k)    = max(R);
    R_range(k)  = range(R);
    R_rms(k)    = rms(R);
    R_cv(k)     = R_std(k) / R_mean(k);
    R_n(k)      = numel(R);
    R_target(k) = extractTargetResistanceOhm(fname);
    if ~isfinite(R_target(k))
        warning('No target resistance found for %s; trace retained.', fname);
    end
end

%% ================= SORT BY MEAN RESISTANCE, LOW TO HIGH, THEN EXCLUDE =================
validFiles = isfinite(R_mean) & R_mean > 0 & ~cellfun(@isempty, R_all);

fileList = fileList(validFiles);
R_all    = R_all(validFiles);
t_all    = t_all(validFiles);

R_mean   = R_mean(validFiles);
R_median = R_median(validFiles);
R_std    = R_std(validFiles);
R_min    = R_min(validFiles);
R_max    = R_max(validFiles);
R_range  = R_range(validFiles);
R_rms    = R_rms(validFiles);
R_cv     = R_cv(validFiles);
R_n      = R_n(validFiles);
R_target = R_target(validFiles);

[~, sortIdx] = sort(R_mean, 'ascend');

fileList = fileList(sortIdx);
R_all    = R_all(sortIdx);
t_all    = t_all(sortIdx);

R_mean   = R_mean(sortIdx);
R_median = R_median(sortIdx);
R_std    = R_std(sortIdx);
R_min    = R_min(sortIdx);
R_max    = R_max(sortIdx);
R_range  = R_range(sortIdx);
R_rms    = R_rms(sortIdx);
R_cv     = R_cv(sortIdx);
R_n      = R_n(sortIdx);
R_target = R_target(sortIdx);

nFiles = numel(fileList);

%% Exclude selected resistance levels after low-to-high sorting
if ~isempty(excludeLevelsLowToHigh)
    excludeLevelsLowToHigh = unique(excludeLevelsLowToHigh(:));

    if any(excludeLevelsLowToHigh < 1) || any(excludeLevelsLowToHigh > nFiles)
        error('excludeLevelsLowToHigh contains an index outside 1..%d.', nFiles);
    end

    keepMask = true(nFiles,1);
    keepMask(excludeLevelsLowToHigh) = false;

    fprintf('Excluding resistance levels low-to-high: %s\n', mat2str(excludeLevelsLowToHigh.'));
    fprintf('Excluded files:\n');
    disp(fileList(~keepMask));

    fileList = fileList(keepMask);
    R_all    = R_all(keepMask);
    t_all    = t_all(keepMask);

    R_mean   = R_mean(keepMask);
    R_median = R_median(keepMask);
    R_std    = R_std(keepMask);
    R_min    = R_min(keepMask);
    R_max    = R_max(keepMask);
    R_range  = R_range(keepMask);
    R_rms    = R_rms(keepMask);
    R_cv     = R_cv(keepMask);
    R_n      = R_n(keepMask);
    R_target = R_target(keepMask);

    nFiles = numel(fileList);
end

%% Legend labels
legendLabels = strings(nFiles,1);
for k = 1:nFiles
    legendLabels(k) = sprintf('%.1f %s', R_mean(k)/Rscale, Runit);
end

colors = lines(nFiles);

%% ================= FIGURE 1: R(t) =================
figure('Name','Resistance vs Time');
hold on; grid on; box on;

xlabel('Time (s)');
ylabel(['Resistance (' Runit ')']);
title('Raw R(t) traces');

rawHandles = gobjects(nFiles,1);

for k = 1:nFiles
    rawHandles(k) = plot(t_all{k}, R_all{k}/Rscale, ...
        'Marker', '.', ...
        'LineStyle', 'none', ...
        'Color', colors(k,:), ...
        'DisplayName', legendLabels(k));
end

% Draw thin black dashed +/- tolerance lines around each target R.
% These are excluded from the legend.
if targetToleranceFrac > 0
    targetLevels = unique(R_target(isfinite(R_target) & R_target > 0), 'sorted');

    for iTol = 1:numel(targetLevels)
        yLowTol  = targetLevels(iTol) * (1 - targetToleranceFrac) / Rscale;
        yHighTol = targetLevels(iTol) * (1 + targetToleranceFrac) / Rscale;

        if yLowTol > 0
            yline(yLowTol, 'k--', ...
                'LineWidth', 0.6, ...
                'HandleVisibility','off');
        end

        yline(yHighTol, 'k--', ...
            'LineWidth', 0.6, ...
            'HandleVisibility','off');
    end
end

set(gca, 'YScale', 'log');

if useRtYLimits
    ylim(RtYLimits);
end

% Use legend-only dummy handles so legend markers are larger than plot markers.
legendHandlesFig1 = gobjects(nFiles,1);
for k = 1:nFiles
    legendHandlesFig1(k) = plot(nan, nan, 'o', ...
        'LineStyle', 'none', ...
        'MarkerSize', legendMarkerSizeFig1, ...
        'MarkerFaceColor', colors(k,:), ...
        'MarkerEdgeColor', colors(k,:), ...
        'DisplayName', legendLabels(k));
end
legend(legendHandlesFig1, legendLabels, 'Interpreter','tex', 'Location', 'northwest');

%% ================= STATS TABLE =================
Stats = table( ...
    fileList(:), R_n, R_target, R_mean, R_median, R_std, R_min, R_max, ...
    R_range, R_rms, R_cv, R_target/Rscale, R_mean/Rscale, R_std/Rscale, 100*R_cv, ...
    'VariableNames', { ...
        'File', 'N_points', 'Target_Ohm', 'Mean_Ohm', 'Median_Ohm', 'Std_Ohm', ...
        'Min_Ohm', 'Max_Ohm', 'Range_Ohm', 'RMS_Ohm', ...
        'CoeffVariation', 'Target_PlotUnit', 'Mean_PlotUnit', 'Std_PlotUnit', 'CV_percent' ...
    });

disp(Stats);

%% ================= COMMON SIGMA-R DATA AND FIT =================
x = R_mean/Rscale;
y = R_std/Rscale;

valid = isfinite(x) & isfinite(y) & x > 0 & y > 0;
xv = x(valid);
yv = y(valid);

alpha = NaN;
beta = NaN;
b = NaN;
A = NaN;
COD = NaN;
COD_log = NaN;

if sum(valid) >= 2
    switch fitModel
        case "constant_CV"
            alpha = (xv' * yv) / (xv' * xv);
            b = 0;
            yhat = alpha * xv;

            SS_res = sum((yv - yhat).^2);
            SS_tot = sum((yv - mean(yv)).^2);
            COD = 1 - SS_res / SS_tot;

            fitLabel = sprintf('\\sigma_R = \\alpha<R>\n\\alpha = %.3g %%\nCOD = %.4f', ...
                100*alpha, COD);

        case "linear_offset"
            p = polyfit(xv, yv, 1);
            alpha = p(1);
            b = p(2);
            yhat = polyval(p, xv);

            SS_res = sum((yv - yhat).^2);
            SS_tot = sum((yv - mean(yv)).^2);
            COD = 1 - SS_res / SS_tot;

            fitLabel = sprintf('\\sigma_R = \\alpha<R> + b\n\\alpha = %.3g %%\nb = %.3g %s\nCOD = %.4f', ...
                100*alpha, b, Runit, COD);

        case "power_law"
            pLog = polyfit(log10(xv), log10(yv), 1);
            beta = pLog(1);
            A = 10^pLog(2);
            yhat = A .* xv.^beta;

            SS_res = sum((yv - yhat).^2);
            SS_tot = sum((yv - mean(yv)).^2);
            COD = 1 - SS_res / SS_tot;

            SS_res_log = sum((log10(yv) - log10(yhat)).^2);
            SS_tot_log = sum((log10(yv) - mean(log10(yv))).^2);
            COD_log = 1 - SS_res_log / SS_tot_log;

            fitLabel = sprintf('\\sigma_R = A<R>^{\\beta}\n\\beta = %.4g\nA = %.4g\nCOD = %.4f\nCOD_{log} = %.4f', ...
                beta, A, COD, COD_log);

        otherwise
            error('Unknown fitModel. Use "constant_CV", "linear_offset", or "power_law".');
    end
end

if sum(valid) >= 2
    xfit_lin = linspace(min(xv), max(xv), 400);
    xfit_log = logspace(log10(min(xv)), log10(max(xv)), 400);

    switch fitModel
        case "constant_CV"
            yfit_lin = alpha * xfit_lin;
            yfit_log = alpha * xfit_log;

        case "linear_offset"
            yfit_lin = alpha * xfit_lin + b;
            yfit_log = alpha * xfit_log + b;

        case "power_law"
            yfit_lin = A .* xfit_lin.^beta;
            yfit_log = A .* xfit_log.^beta;
    end
end

%% ================= FIGURE 2: sigma vs mean R, LOG-LOG =================
figure('Name','Sigma vs Mean Resistance - Log Log');
hold on; grid on; box on;

plot(x(valid), y(valid), 'o', 'MarkerSize', 7, 'LineWidth', 1.4, ...
    'DisplayName', 'Data');

if sum(valid) >= 2
    validFitLog = isfinite(xfit_log) & isfinite(yfit_log) & ...
                  xfit_log > 0 & yfit_log > 0;

    plot(xfit_log(validFitLog), yfit_log(validFitLog), '-', ...
        'LineWidth', 1.5, 'DisplayName', 'Fit');

    text(0.05, 0.90, fitLabel, ...
        'Units','normalized', 'FontSize', 11, ...
        'BackgroundColor','w', 'EdgeColor','k', ...
        'Interpreter','tex', 'VerticalAlignment','top');
end

xlabel(['<R> (' Runit ')']);
ylabel(['\sigma_R (' Runit ')']);
title('\sigma_R vs <R> - log-log');
set(gca, 'XScale', 'log', 'YScale', 'log');
legend('Location','best');

%% ================= FIGURE 3: sigma vs mean R, LIN-LIN =================
figure('Name','Sigma vs Mean Resistance - Lin Lin');
hold on; grid on; box on;

plot(x(valid), y(valid), 'o', 'MarkerSize', 7, 'LineWidth', 1.4, ...
    'DisplayName', 'Data');

if sum(valid) >= 2
    validFitLin = isfinite(xfit_lin) & isfinite(yfit_lin);

    plot(xfit_lin(validFitLin), yfit_lin(validFitLin), '-', ...
        'LineWidth', 1.5, 'DisplayName', 'Fit');

    text(0.05, 0.90, fitLabel, ...
        'Units','normalized', 'FontSize', 11, ...
        'BackgroundColor','w', 'EdgeColor','k', ...
        'Interpreter','tex', 'VerticalAlignment','top');
end

xlabel(['<R> (' Runit ')']);
ylabel(['\sigma_R (' Runit ')']);
title('\sigma_R vs <R> - lin-lin');
set(gca, 'XScale', 'linear', 'YScale', 'linear');
legend('Location','best');

%% ================= FIGURE 4: per-state R histograms =================
figure('Name','Per-state R Histograms');
hold on; grid on; box on;

histHandles = gobjects(nFiles,1);

for k = 1:nFiles
    Rplot = R_all{k} / Rscale;
    Rplot = Rplot(isfinite(Rplot) & Rplot > 0);

    if useDistributionXLimits
        Rplot = Rplot(Rplot >= distributionXLimits(1) & ...
                      Rplot <= distributionXLimits(2));
    end

    if isempty(Rplot)
        continue;
    end

    if useLogXDistribution
        edges = logspace(log10(min(Rplot)), log10(max(Rplot)), nHistBins + 1);
    else
        edges = linspace(min(Rplot), max(Rplot), nHistBins + 1);
    end

    counts = histcounts(Rplot, edges);

    if normalizeHistogramCounts
        counts = counts ./ max(counts);
    end

    if useLogXDistribution
        centers = sqrt(edges(1:end-1) .* edges(2:end));
    else
        centers = 0.5 * (edges(1:end-1) + edges(2:end));
    end

    % Draw histogram bins explicitly as rectangles using the actual bin edges.
    % This preserves the original filled-bar look, colors, and transparency,
    % but avoids visual gaps on log-scaled x-axes that can occur with bar(centers,...).
    nBinsActual = numel(counts);
    Xpatch = [edges(1:end-1); edges(2:end); edges(2:end); edges(1:end-1)];
    Ypatch = [zeros(1,nBinsActual); zeros(1,nBinsActual); counts; counts];

    histHandles(k) = patch(Xpatch, Ypatch, colors(k,:), ...
        'FaceAlpha', 0.45, ...
        'EdgeAlpha', 0.15, ...
        'EdgeColor', colors(k,:), ...
        'DisplayName', legendLabels(k));
end

xlabel(['R distribution (' Runit ')']);

if normalizeHistogramCounts
    ylabel('Normalized count');
else
    ylabel('Count');
end

title('Per-state R distributions');

if useLogXDistribution
    set(gca, 'XScale', 'log');
else
    set(gca, 'XScale', 'linear');
end

if useDistributionXLimits
    xlim(distributionXLimits);
end

set(gca, 'YScale', 'linear');

validHistHandles = isgraphics(histHandles);
legend(histHandles(validHistHandles), legendLabels(validHistHandles), ...
    'Interpreter','tex', 'Location','northwest');

%% ================= FIGURE 5: programmed R vs target R, LOG-LOG =================
% Programmed resistance is the arithmetic mean of valid measured samples.
% Error bars represent +/- one sample standard deviation (not uncertainty
% of the mean). Non-positive lower endpoints cannot be shown on a log axis.
% The shaded region is the requested target tolerance, not measured noise.
validTarget = isfinite(R_target) & R_target > 0 & ...
              isfinite(R_mean) & R_mean > 0 & ...
              isfinite(R_std) & R_std >= 0;

if any(validTarget)
    figure('Name','Programmed R vs Target R - Log Log');
    hold on; grid on; box on;

    xTarget = R_target(validTarget) / Rscale;
    yProg = R_mean(validTarget) / Rscale;
    yErrUpper = R_std(validTarget) / Rscale;
    yErrLower = yErrUpper;
    yErrLower(yProg - yErrLower <= 0) = NaN;
    lowerEndpoints = yProg - yErrLower;
    minRef = min([xTarget(:); yProg(:); lowerEndpoints(isfinite(lowerEndpoints))]);
    maxRef = max([xTarget(:); yProg(:) + yErrUpper(:)]);
    if minRef == maxRef
        minRef = minRef / 1.1;
        maxRef = maxRef * 1.1;
    end

    if targetToleranceFrac > 0
        minRef = min(minRef, min(xTarget(:)) * (1 - min(targetToleranceFrac, 0.999)));
        maxRef = max(maxRef, max(xTarget(:)) * (1 + targetToleranceFrac));
    end

    refLine = logspace(log10(minRef), log10(maxRef), 300);

    % Shaded +/- tolerance band around y = x.
    if targetToleranceFrac > 0
        lowerBand = refLine .* (1 - targetToleranceFrac);
        upperBand = refLine .* (1 + targetToleranceFrac);

        validBand = lowerBand > 0 & isfinite(lowerBand) & isfinite(upperBand);

        fill([refLine(validBand), fliplr(refLine(validBand))], ...
             [lowerBand(validBand), fliplr(upperBand(validBand))], ...
             [0.3 0.3 0.3], ...
             'FaceAlpha', 0.25, ...
             'EdgeColor', 'none', ...
             'DisplayName', sprintf('\\pm %.3g%% tolerance', targetTolerancePercent));
    end

    plot(refLine, refLine, 'k--', ...
        'LineWidth', 1.2, ...
        'DisplayName', 'y = x');

    errorbar(xTarget, yProg, yErrLower, yErrUpper, 'o', ...
        'MarkerSize', 7, ...
        'LineWidth', 1.4, ...
        'DisplayName', 'Data: arithmetic mean \pm standard deviation');

    xlabel(['Target R (' Runit ')']);
    ylabel(['Programmed R, arithmetic mean (' Runit ')']);
    title('Programmed R vs target R - log-log');
    set(gca, 'XScale', 'log', 'YScale', 'log');
    legend('Location','best', 'Interpreter','tex');
else
    warning('No valid target R values found for programmed-vs-target plot.');
end


%% ================= EXPORT =================
if exportStats
    writetable(Stats, exportFile);
    fprintf('\nExported statistics to:\n%s\n', exportFile);
end

%% ================= AUTO-SAVE FIGURES =================
if autoSaveFigures
    saveAllOpenFigures_v1_alt();
end

%% ========================================================================
%% LOCAL FUNCTIONS
%% ========================================================================


function Rtarget = extractTargetResistanceOhm(fname)
    % Filename first: 600ohm.csv, target_100000_ohm.csv, device_10kOhm.csv.
    % Explicit resistance units prevent device IDs/dates being used as targets.
    % If no unambiguous filename value exists, use explicit target metadata.
    Rtarget = NaN;
    [~, base, ~] = fileparts(fname);
    number = '([+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)';
    prefix = '([kKmMGg]?)';
    unit = '(?:[oO][hH][mM][sS]?|Ω|Ω)';
    pattern = ['(?<![\d.\-])' number '[ _]*' prefix '[ _]*' unit '(?![A-Za-z])'];
    matches = regexp(base, pattern, 'tokens');
    if numel(matches) == 1
        Rtarget = resistanceTokensToOhm(matches{1});
        if isfinite(Rtarget) && Rtarget > 0, return; end
    end

    % Only inspect metadata before the actual numerical table header.
    fid = fopen(fname, 'rt');
    if fid < 0, return; end
    cleanup = onCleanup(@() fclose(fid)); %#ok<NASGU>
    key = '(?i)^\s*#?\s*(?:r[ _]*target|target[ _]*r(?:esistance)?|target)(?:[ _]*(?:ohms?|Ω|Ω))?';
    valuePattern = [key '(?:\s*[:=,;]\s*|\s+)' number '\s*' prefix '\s*(?:' unit ')?\s*[,;]*\s*$'];
    for i = 1:80
        line = fgetl(fid);
        if ~ischar(line), break; end
        if ~isempty(regexpi(line, '^\s*(?:time_s|time|t|V1)\s*[,;\t ]', 'once'))
            break;
        end
        tokens = regexp(line, valuePattern, 'tokens', 'once');
        if ~isempty(tokens)
            Rtarget = resistanceTokensToOhm(tokens);
            if isfinite(Rtarget) && Rtarget > 0, return; end
        end
    end
    Rtarget = NaN;
end

function value = resistanceTokensToOhm(tokens)
    value = str2double(tokens{1});
    if numel(tokens) < 2, return; end
    switch tokens{2}
        case {'k','K'}
            value = value * 1e3;
        case 'M'
            value = value * 1e6;
        case 'm'
            value = value * 1e-3;
        case {'G','g'}
            value = value * 1e9;
    end
end

function [t, R] = readRtRawFile(fname, inputFormat)
    % Robust reader for both:
    %   new format: header-based columns such as time_s/R_ohm
    %   old format: metadata lines followed by V1 Time I1 [R]
    %
    % Old format support:
    %   - If R column exists, use it.
    %   - If R column does not exist but V1 and I1 exist, calculate:
    %       R = abs(V1 ./ I1)
    %   - Handles comma, tab, semicolon, and whitespace separated data.
    %   - Handles metadata above the real column header.

    inputFormat = string(inputFormat);

    switch inputFormat
        case "new"
            T = readFlexibleTableFromHeader(fname, ["time_s","time","t","R_ohm","Resistance_ohm","resistance","R"]);
            varNames = string(T.Properties.VariableNames);

            if any(strcmpi(varNames, 'time_s'))
                t = T{:, strcmpi(varNames, 'time_s')};
            elseif any(strcmpi(varNames, 'time'))
                t = T{:, strcmpi(varNames, 'time')};
            elseif any(strcmpi(varNames, 't'))
                t = T{:, strcmpi(varNames, 't')};
            else
                t = T{:,1};
            end

            if any(strcmpi(varNames, 'R_ohm'))
                R = T{:, strcmpi(varNames, 'R_ohm')};
            elseif any(strcmpi(varNames, 'Resistance_ohm'))
                R = T{:, strcmpi(varNames, 'Resistance_ohm')};
            elseif any(strcmpi(varNames, 'resistance'))
                R = T{:, strcmpi(varNames, 'resistance')};
            elseif any(strcmpi(varNames, 'R'))
                R = T{:, strcmpi(varNames, 'R')};
            else
                if width(T) < 3
                    error('New format has fewer than 3 columns and no resistance column.');
                end
                R = T{:,3};
            end

        case "old"
            T = readFlexibleTableFromHeader(fname, ["V1","Time","I1","R"]);
            varNames = string(T.Properties.VariableNames);

            if any(strcmpi(varNames, 'Time'))
                t = T{:, strcmpi(varNames, 'Time')};
            elseif width(T) >= 2
                t = T{:,2};
            else
                error('Old format has no Time column and fewer than 2 columns.');
            end

            if any(strcmpi(varNames, 'R'))
                R = T{:, strcmpi(varNames, 'R')};

            elseif any(strcmpi(varNames, 'V1')) && any(strcmpi(varNames, 'I1'))
                V1 = T{:, strcmpi(varNames, 'V1')};
                I1 = T{:, strcmpi(varNames, 'I1')};
                R = abs(V1 ./ I1);

            elseif width(T) >= 4
                R = T{:,4};

            elseif width(T) >= 3
                % Fallback for old 3-column files without preserved names:
                % assume columns are V1, Time, I1.
                V1 = T{:,1};
                I1 = T{:,3};
                R = abs(V1 ./ I1);

            else
                error('Old format needs either R column or V1/Time/I1 columns.');
            end

        otherwise
            error('Unknown inputFormat. Use "new" or "old".');
    end

    t = double(t);
    R = double(R);
end

function T = readFlexibleTableFromHeader(fname, expectedNames)
    % Find the actual data header line, then read from there.
    % This avoids problems with old instrument metadata rows such as:
    %   I/V-t Sampling    I/V-t Sampling_DP
    %   RecordTime        ...
    %   Device ID         ...
    %   V1    Time    I1

    lines = readlines(fname);
    lines = strip(lines);

    headerLine = 1;
    expectedNames = string(expectedNames);

    for i = 1:numel(lines)
        thisLine = lines(i);

        if strlength(thisLine) == 0
            continue;
        end

        if startsWith(thisLine, "#")
            continue;
        end

        tokens = splitIntoTokens(thisLine);
        tokensClean = matlab.lang.makeValidName(tokens);

        nMatches = 0;
        for j = 1:numel(expectedNames)
            nMatches = nMatches + any(strcmpi(tokensClean, matlab.lang.makeValidName(expectedNames(j))));
        end

        % Require at least two expected tokens to avoid matching metadata.
        if nMatches >= 2
            headerLine = i;
            break;
        end
    end

    opts = detectImportOptions(fname, ...
        'FileType', 'text', ...
        'NumHeaderLines', headerLine - 1, ...
        'Delimiter', {'\t', ',', ';', ' '}, ...
        'MultipleDelimsAsOne', true, ...
        'CommentStyle', '#');

    opts.VariableNamingRule = 'preserve';

    T = readtable(fname, opts);

    % Normalize variable names to valid MATLAB names for robust indexing.
    T.Properties.VariableNames = matlab.lang.makeValidName(string(T.Properties.VariableNames));

    % Drop fully empty columns if the instrument produced trailing separators.
    keepCols = true(1, width(T));
    for c = 1:width(T)
        col = T{:,c};
        if isnumeric(col)
            keepCols(c) = any(isfinite(col));
        else
            keepCols(c) = any(strlength(string(col)) > 0);
        end
    end
    T = T(:, keepCols);
end

function tokens = splitIntoTokens(line)
    line = string(line);
    tokens = regexp(line, '[^\s,;\t]+', 'match');
    tokens = string(tokens);
end
