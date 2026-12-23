%% Plot I–V curves from multiple CSV files
% Full processing is repeated independently for every file in fileList.

clear; clc; close all;
soft_red = [0.8500 0.3250 0.0980];   % MATLAB default soft red/orange

% ===== USER: Extract representative I-V curve =====
extractRepresentativeIV = true;

% ===== USER: Input files (empty = choose interactively) =====
forming_filename = ''; % optional FORM CSV; leave empty to choose or skip
fileList = {};         % e.g. {'C:/data/device/cycling.csv'}

scriptFolder = fileparts(mfilename('fullpath'));
addpath(fullfile(scriptFolder, 'helpers'));
if isempty(fileList)
    [names, dataFolder] = uigetfile('*.csv', 'Select HRSMU cycling CSV file(s)', 'MultiSelect', 'on');
    if isequal(names, 0), return; end
    if ischar(names), names = {names}; end
    fileList = cellfun(@(n) fullfile(dataFolder,n), names, 'UniformOutput', false);
end
% All selected cycling files should belong to the same device.
currentFolder = fileparts(fileList{1});
if isempty(currentFolder), currentFolder = pwd; end
if isempty(forming_filename)
    [name, folder] = uigetfile('*.csv', 'Select optional FORM CSV (Cancel to skip)', [currentFolder filesep]);
    if ~isequal(name,0), forming_filename = fullfile(folder,name); end
end
[parent1, folderName] = fileparts(currentFolder);
[parent2, chipnum] = fileparts(parent1);
[~, batch] = fileparts(parent2);
outDir = fullfile(currentFolder, 'D2D');
if ~isfolder(outDir), mkdir(outDir); end

% ===== USER: N first and last points to fit the Ohmic region of conduction =====
Nfit = 8;

% ===== USER: set number of N cycles to use =====
useAllCycles = true;
startIdx = 1;
Ncycles = 60;

% ===== USER: tweak moving average if Vform, Vset extraction fails due to noise =====
useMoreSmoothing = false;
movmeadianVal = 20;
movmeanVal = 11;

% ===== USER: Extraction of Vform settings =====
Vwin_form = [0.7 12];
Nq_form = 801;
useLogRInterp_form = true;

% ===== USER: Extraction of Vset settings =====
Vwin          = [0.3 5];
Nq            = 801;
useLogRInterp = true;

% ===== USER: Extraction of Vreset settings =====
Vwin_reset          = [-5 -0.3];
Nq_reset            = 801;
useLogRInterp_reset = true;

% HRS,LRS are averaged over region Vlow_LH ≤ V ≤ Vset - Vhigh_off;
Vlow_LH   = 0.06;
Vhigh_off = 0.3;
minPtsR   = 5;

% ===== USER: Cycle detection settings =====
V0tol    = 5e-3;
VposMin  = 0.2;
VnegMin  = 0.2;

% ===== USER: save figures with title or without title =====
useTitleAsName = false;

% ===== USER: export every open figure to re-plottable CSV files =====
exportFiguresToCSV = false;

% Each processed input file gets its own subfolder to avoid overwriting CSVs.
figureCSVRootFolder = currentFolder;

% Figure file names are not regulated by useTitleAsName anymore
setupAutoFigureSave(300, true)

set(groot, ...
    'defaultFigureUnits', 'centimeters', ...
    'defaultFigurePosition', [2 2 15 11], ...
    'defaultAxesFontName', 'Arial', ...
    'defaultAxesFontSize', 13, ...
    'defaultAxesLineWidth', 0.8, ...
    'defaultLineLineWidth', 1.5, ...
    'defaultAxesBox', 'on', ...
    'defaultAxesTickDir', 'out');

w = 600;
h = 400;

if ~isfolder(outDir)
    error('Output folder does not exist: %s', outDir);
end

userConfirmedNoForming = isempty(forming_filename);

%% ===================== MAIN LOOP =====================
for kFile = 1:numel(fileList)

    close all;

    input_fname = fileList{kFile};
    [~, inputBase, inputExt] = fileparts(input_fname);

    fprintf('\n============================================================\n');
    fprintf('Processing file %d / %d: %s\n', kFile, numel(fileList), input_fname);
    fprintf('============================================================\n');

    hasFormingData = false;
    Vform_text = 'V_{form}: n/a';
    Vform_out = NaN;
    nFormingCyclesDetected = 0;

    V_form = [];
    I_form = [];
    I_form_signed = [];

    %% ---------------- Read and preprocess current C2C file ----------------
    fname = input_fname;

    [V, I] = readIVdataFlexible(fname);

    valid = isfinite(V) & isfinite(I);
    V = V(valid);
    I = I(valid);

    R = V ./ I;

    cycles = splitCycles_0pos0neg0(V, V0tol, VposMin, VnegMin);

    if ~useAllCycles
        nCyc0 = numel(cycles);

        if nCyc0 == 0
            warning('No cycles found in %s.', fname);
            cycles = [];
        else
            startIdx_use = startIdx;

            if startIdx_use < 1 || startIdx_use > nCyc0
                warning('startIdx (%d) is outside valid range 1..%d. Clamping it.', startIdx_use, nCyc0);
            end

            startIdx_use = max(1, min(round(startIdx_use), nCyc0));
            endIdx_use = min(startIdx_use + Ncycles - 1, nCyc0);

            cycles = cycles(startIdx_use:endIdx_use);
        end
    end

    if isempty(cycles)
        warning('No valid cycles found in %s. Skipping this file.', fname);
        continue;
    end

    L = cycles(1).i2 - cycles(1).i0 + 1;

    Rcycles = nan(numel(cycles), L);
    Icycles = nan(numel(cycles), L);

    for c = 1:numel(cycles)
        idx = cycles(c).i0 : cycles(c).i2;

        if numel(idx) == L
            Rcycles(c,:) = R(idx);
            Icycles(c,:) = I(idx);
        end
    end

    Imean = mean(Icycles,1,'omitnan');
    Rmean = mean(Rcycles,1,'omitnan'); %#ok<NASGU>
    Vcycle = V(cycles(1).i0 : cycles(1).i2);

    %% ---------------- Investigate conduction ----------------
    err = nan(numel(cycles),1);

    for c = 1:numel(cycles)
        Ic = Icycles(c,:);

        if all(isfinite(Ic))
            err(c) = mean((log10(abs(Ic)) - log10(abs(Imean))).^2, 'omitnan');
        end
    end

    [~, idxBest] = min(err);

    Ibest = Icycles(idxBest,:);
    Vbest = Vcycle;

    %% ---------------- Write representative I-V curve ----------------
    if extractRepresentativeIV
        representativeOutFile = fullfile(outDir, 'Representative_I_V.csv');

        T_rep = table( ...
            Vbest(:), ...
            Ibest(:), ...
            abs(Ibest(:)), ...
            repmat(idxBest, numel(Vbest), 1), ...
            repmat(string(input_fname), numel(Vbest), 1), ...
            'VariableNames', { ...
                'Voltage_V', ...
                'Current_A', ...
                'AbsCurrent_A', ...
                'RepresentativeCycleIndex', ...
                'SourceFile' ...
            });

        writetable(T_rep, representativeOutFile);
        fprintf('Saved representative I-V file: %s\n', representativeOutFile);
    end

    mask = Vbest > 0;
    Vpos = Vbest(mask);
    Ipos = Ibest(mask);

    mask = Vbest < 0;
    Vneg = Vbest(mask);
    Ineg = Ibest(mask);

    figure; hold on; grid on;
    xlabel('|Voltage| (V)');
    ylabel('|Current| (A)');
    setOptionalTitle(gca, sprintf('%s C%s %s Conduction', ...
        batch, chipnum, strrep(folderName, '_', ' ')), useTitleAsName);
    set(gca,'YScale','log')
    set(gca,'XScale','log')

    set(gcf,'Units','pixels','Position',[30 120+h w h])

    loglog(-Vneg, abs(Ineg), "o", 'LineWidth',1.5); hold on;
    loglog(Vpos, abs(Ipos), "o", 'LineWidth',1.5);

    legend("-V", "+V", "Location","east")

    %% ---------------- Add Ohmic region gradient lines ----------------
    x = Vpos(:);
    y = abs(Ipos(:));

    valid = isfinite(x) & isfinite(y) & (x > 0) & (y > 0);
    x = x(valid);
    y = y(valid);

    if numel(x) >= Nfit
        x1 = x(1:Nfit);
        y1 = y(1:Nfit);
        p1 = polyfit(log(x1), log(y1), 1);

        x2 = x(end-Nfit+1:end);
        y2 = y(end-Nfit+1:end);
        p2 = polyfit(log(x2), log(y2), 1);

        xl = xlim;
        xfit = logspace(log10(xl(1)), log10(xl(2)), 200);

        yfit1 = exp(polyval(p1, log(xfit)));
        yfit2 = exp(polyval(p2, log(xfit)));

        plot(xfit, yfit1, 'k-', 'LineWidth', 1.5, 'HandleVisibility','off');
        plot(xfit, yfit2, 'k-', 'LineWidth', 1.5, 'HandleVisibility','off');

        % text(exp(mean(log(x1))), exp(mean(log(y1))), sprintf('m_1 = %.2f', p1(1)), ...
        %     'HorizontalAlignment','center', ...
        %     'VerticalAlignment','bottom', ...
        %     'FontWeight','bold');
        % 
        % text(exp(mean(log(x2))), exp(mean(log(y2))), sprintf('m_2 = %.2f', p2(1)), ...
        %     'HorizontalAlignment','center', ...
        %     'VerticalAlignment','top', ...
        %     'FontWeight','bold');
    end

    %% ---------------- Extract forming ----------------
    current_forming_filename = forming_filename;

    if isfile(current_forming_filename)
        try
            [V_form, I_form_signed] = readIVdataFlexible(current_forming_filename);

            if ~isempty(V_form) && ~isempty(I_form_signed)
                I_form = abs(I_form_signed);

                valid = isfinite(V_form) & isfinite(I_form_signed);
                V_form = V_form(valid);
                I_form = I_form(valid);
                I_form_signed = I_form_signed(valid);

                if ~isempty(V_form) && ~isempty(I_form_signed)
                    cycles_form = splitCycles_forming(V_form, V0tol, VposMin, VnegMin);
                    nFormingCyclesDetected = numel(cycles_form);
                    Vform_vec = nan(numel(cycles_form),1);

                    for c = 1:numel(cycles_form)
                        idxPos_form = cycles_form(c).i0 : cycles_form(c).i1;
                        Vc_form = V_form(idxPos_form);
                        Ic_form = I_form_signed(idxPos_form);

                        [Vform_tmp, ~] = extractVset_oneCycle_interpFirst( ...
                            Vc_form, Ic_form, Vwin_form, Nq_form, useLogRInterp_form, ...
                            useMoreSmoothing, movmeadianVal, movmeanVal);

                        Vform_vec(c) = Vform_tmp;
                    end

                    Vform_valid = Vform_vec(isfinite(Vform_vec));

                    fprintf('\nForming file: %s\n', current_forming_filename);
                    if isempty(Vform_valid)
                        fprintf('  No valid Vform values found.\n');
                        Vform_text = 'V_{form}: n/a';
                        Vform_out = NaN;
                    else
                        for c = 1:numel(Vform_vec)
                            fprintf('  form cycle %d: Vform=%.6g V\n', c, Vform_vec(c));
                        end

                        if numel(Vform_valid) == 1
                            Vform_text = sprintf('V_{form} = %.3g V', Vform_valid(1));
                        else
                            Vform_text = sprintf('V_{form} = %.3g - %.3g V', ...
                                min(Vform_valid), max(Vform_valid));
                        end

                        Vform_out = mean(Vform_valid,'omitnan');
                        hasFormingData = true;
                    end
                else
                    fprintf('\nForming file: %s\n', current_forming_filename);
                    fprintf('  Forming file exists but contains no valid data.\n');
                end
            else
                fprintf('\nForming file: %s\n', current_forming_filename);
                fprintf('  Forming file exists but does not have at least 2 columns.\n');
            end

        catch ME
            fprintf('\nForming file: %s\n', current_forming_filename);
            fprintf('  Skipping forming extraction: %s\n', ME.message);
        end

    else
        if ~userConfirmedNoForming
            msg = {'Forming file not found:', char(current_forming_filename), 'Continue without it?'};

            f = uifigure('Position',[100 100 350 140]);
            movegui(f,'center');

            choice = uiconfirm(f, msg, ...
                'Forming file not found', ...
                'Options',{'Yes','No'}, ...
                'DefaultOption',1, ...
                'CancelOption',2);

            delete(f);

            if strcmp(choice, 'Yes')
                fprintf('\nForming file not found: %s\n', current_forming_filename);
                fprintf('  User confirmed that continuing without forming data is correct.\n');
                userConfirmedNoForming = true;
            else
                error('Forming file "%s" was not found and user did not confirm continuing without it.', current_forming_filename);
            end
        end
    end

    %% ---------------- Plot all C2C cycles ----------------
    figure;
    mainax = axes; %#ok<NASGU>
    hold on; grid on;

    xlabel('Voltage (V)');
    ylabel('|Current| (A)');
    setOptionalTitle(gca, sprintf('%s C%s %s C2C I-V', ...
        batch, chipnum, strrep(folderName, '_', ' ')), useTitleAsName);
    set(gca,'YScale','log')

    set(gcf,'Units','pixels','Position',[30+w 120+h w h])

    nCyc = numel(cycles);

    blueStart = [0.78 0.87 1.00];
    blueEnd   = [0.00 0.20 0.80];

    blueMap = [ ...
        linspace(blueStart(1), blueEnd(1), nCyc).', ...
        linspace(blueStart(2), blueEnd(2), nCyc).', ...
        linspace(blueStart(3), blueEnd(3), nCyc).'  ...
    ];

    for c = 1:nCyc
        idx = cycles(c).i0 : cycles(c).i2;

        semilogy(V(idx), abs(I(idx)), ...
            'LineWidth', 0.3, ...
            'Color', blueMap(c,:), ...
            'HandleVisibility', 'off');
    end

    colormap(blueMap)
    cb = colorbar;
    cb.Label.String = 'Cycle index';
    cb.Ticks = linspace(0,1,5);
    cb.TickLabels = round(linspace(1,nCyc,5));
    cb.Position = [0.94 0.1 0.015 0.85];

    semilogy(nan, nan, 'LineWidth', 0.8, 'Color', blueEnd, ...
        'DisplayName', sprintf('%d cycles', nCyc));

    semilogy(Vcycle, abs(Ibest), 'LineWidth',1, 'Color', soft_red, ...
        'DisplayName','Representative')

    legend show
    legend(Location="east")

    %% ---------------- Inset of forming ----------------
    if hasFormingData && ~isempty(V_form) && ~isempty(I_form)
        inset_ax = axes('Position',[0.18 0.15 0.25 0.25]);

        semilogy(inset_ax, V_form, I_form, 'LineWidth',1)
        setOptionalTitle(inset_ax, 'Electroforming', useTitleAsName);
        text(inset_ax, 0.5, 0.2, Vform_text, ...
            'Units','normalized', ...
            'VerticalAlignment','top', ...
            'HorizontalAlignment','left', ...
            'FontWeight','bold');
        grid(inset_ax,'on');

        box(inset_ax,'on')
        inset_ax.XMinorTick = 'on';
        inset_ax.YMinorTick = 'on';
        inset_ax.XMinorGrid = 'on';
        inset_ax.YMinorGrid = 'on';
    end

    %% ---------------- Extract Vset / Vreset / HRS / LRS per cycle ----------------
    Vset_vec    = nan(numel(cycles),1);
    Vreset_vec  = nan(numel(cycles),1);
    LRS_vec     = nan(numel(cycles),1);
    HRS_vec     = nan(numel(cycles),1);
    LRSstd_vec  = nan(numel(cycles),1);
    HRSstd_vec  = nan(numel(cycles),1);

    for c = 1:numel(cycles)
        idxPos = cycles(c).i0 : cycles(c).i1;
        Vc = V(idxPos);
        Ic = I(idxPos);

        [Vset, ~] = extractVset_oneCycle_interpFirst( ...
            Vc, Ic, Vwin, Nq, useLogRInterp, useMoreSmoothing, movmeadianVal, movmeanVal);
        Vset_vec(c) = Vset;

        idxNeg = cycles(c).i1 : cycles(c).i2;
        Vc_neg = V(idxNeg);
        Ic_neg = I(idxNeg);

        [Vreset, ~] = extractVreset_oneCycle_interpFirst( ...
            Vc_neg, Ic_neg, Vwin_reset, Nq_reset, useLogRInterp_reset, ...
            useMoreSmoothing, movmeadianVal, movmeanVal);
        Vreset_vec(c) = Vreset;

        if ~isfinite(Vset), continue; end

        Vhigh = Vset - Vhigh_off;
        if ~(Vhigh > Vlow_LH), continue; end

        m = isfinite(Vc) & isfinite(Ic) & (Ic ~= 0);
        Vp = Vc(m);
        Ip = Ic(m);
        if numel(Vp) < 6, continue; end
        Rp = abs(Vp) ./ abs(Ip);

        [~, iPk_rel] = max(Vp);

        Vup_raw = Vp(1:iPk_rel);
        Rup_raw = Rp(1:iPk_rel);
        keepUp = [true; diff(Vup_raw) >= 0];
        Vup = Vup_raw(keepUp);
        Rup = Rup_raw(keepUp);

        Vdn_raw = Vp(iPk_rel:end);
        Rdn_raw = Rp(iPk_rel:end);
        keepDn = [diff(Vdn_raw) <= 0; true];
        Vdn = Vdn_raw(keepDn);
        Rdn = Rdn_raw(keepDn);

        mH = (Vup >= Vlow_LH) & (Vup <= Vhigh) & isfinite(Rup);
        if nnz(mH) >= minPtsR
            HRS_vec(c)    = mean(Rup(mH), 'omitnan');
            HRSstd_vec(c) = std (Rup(mH), 'omitnan');
        end

        mL = (Vdn >= Vlow_LH) & (Vdn <= Vhigh) & isfinite(Rdn);
        if nnz(mL) >= minPtsR
            LRS_vec(c)    = mean(Rdn(mL), 'omitnan');
            LRSstd_vec(c) = std (Rdn(mL), 'omitnan');
        end
    end

    %% ---------------- Endurance plot ----------------
    LRS_valid = LRS_vec(isfinite(LRS_vec));
    HRS_valid = HRS_vec(isfinite(HRS_vec));

    % Arithmetic statistics (retained for comparison with literature)
    meanL = mean(LRS_valid,'omitnan');
    stdL  = std(LRS_valid,'omitnan');
    meanH = mean(HRS_valid,'omitnan');
    stdH  = std(HRS_valid,'omitnan');

    % Geometric statistics
    % Only strictly positive resistance values can be used.
    LRS_geo_valid = LRS_valid(LRS_valid > 0);
    HRS_geo_valid = HRS_valid(HRS_valid > 0);

    if ~isempty(LRS_geo_valid)
        gmeanL = exp(mean(log(LRS_geo_valid)));
        gstdL  = exp(std(log(LRS_geo_valid)));
    else
        gmeanL = NaN;
        gstdL  = NaN;
    end

    if ~isempty(HRS_geo_valid)
        gmeanH = exp(mean(log(HRS_geo_valid)));
        gstdH  = exp(std(log(HRS_geo_valid)));
    else
        gmeanH = NaN;
        gstdH  = NaN;
    end

    figure;
    set(gcf,'Units','pixels','Position',[30 60 w h])

    semilogy(LRS_vec,'o','LineWidth',1,'Color', soft_red, 'MarkerFaceColor', soft_red); hold on; 
    semilogy(HRS_vec,'o','LineWidth',1,'Color', soft_red);

    yl = ylim;
    ylim([yl(1)*0.8 yl(2)*1.4]);

    xpos = max([numel(LRS_vec), numel(HRS_vec)]) * 0.5;

    if isfinite(gmeanL)
        text(xpos, gmeanL*1.75, ...
            sprintf('<R>_g = %.3g\\Omega\n\\sigma_g = %.3g\n\\sigma/<R> = %.3g', ...
                    gmeanL, gstdL, stdL/meanL), ...
            'VerticalAlignment','middle', ...
            'HorizontalAlignment','center', ...
            'FontWeight','bold', ...
            'Interpreter','tex');
    end

    if isfinite(gmeanH)
        text(xpos, gmeanH*0.65, ...
            sprintf('<R>_g = %.3g\\Omega\n\\sigma_g = %.3g\n\\sigma/<R> = %.3g', ...
                    gmeanH, gstdH, stdH/meanH), ...
            'VerticalAlignment','middle', ...
            'HorizontalAlignment','center', ...
            'FontWeight','bold', ...
            'Interpreter','tex');
    end

    % if isfinite(gmeanH) && isfinite(gmeanL) && gmeanL ~= 0
    %     text(2, yl(2)*(1-0.3), sprintf('ON/OFF= %.1g', gmeanH/gmeanL), ...
    %         'VerticalAlignment','middle', 'FontWeight','bold');
    % end

    legend("LRS", "HRS")
    xlabel("Cycle count")
    ylabel("Resistance (\Omega)")
    setOptionalTitle(gca, sprintf('%s C%s %s Endurance', ...
        batch, chipnum, strrep(folderName, '_', ' ')), useTitleAsName);
    grid on;

    %% ---------------- CDF plot of LRS and HRS ----------------
    Lcdf = sort(LRS_vec(isfinite(LRS_vec)));
    Hcdf = sort(HRS_vec(isfinite(HRS_vec)));

    PL = (1:numel(Lcdf)) / max(numel(Lcdf),1);
    PH = (1:numel(Hcdf)) / max(numel(Hcdf),1);

    figure;
    set(gcf,'Units','pixels','Position',[30+w 60 w h])

    if ~isempty(Lcdf)
        semilogx(Lcdf, PL, 'o-', 'LineWidth', 1, 'Color', soft_red, 'MarkerFaceColor', soft_red); hold on;
    else
        hold on;
    end
    if ~isempty(Hcdf)
        semilogx(Hcdf, PH, 'o-', 'LineWidth', 1, 'Color', soft_red)
    end

    grid on;
    xlabel('Resistance (\Omega)')
    ylabel('Cumulative probability')
    legend('LRS','HRS')
    setOptionalTitle(gca, sprintf('%s C%s %s CDF', ...
        batch, chipnum, strrep(folderName, '_', ' ')), useTitleAsName);

    if isfinite(meanH) && isfinite(meanL) && meanL ~= 0
        text(0.03, 0.91, sprintf('ON/OFF= %.1g', meanH/meanL), ...
        'Units','normalized', ...
        'HorizontalAlignment','left', ...
        'VerticalAlignment','top', ...
        'FontWeight','bold');
    end

    %% ---------------- Histogram of HRS, LRS ----------------
    nbins = 100;

    Lhist = LRS_vec(isfinite(LRS_vec));
    Hhist = HRS_vec(isfinite(HRS_vec));

if ~isempty(Lhist) && ~isempty(Hhist)

    Lhist = Lhist(isfinite(Lhist) & Lhist > 0);
    Hhist = Hhist(isfinite(Hhist) & Hhist > 0);

    if ~isempty(Lhist) && ~isempty(Hhist)

        % [left bottom width height]
        % Centered in x, near bottom in y
        inset_ax2 = axes('Position', [0.375 0.15 0.25 0.25], ...
                         'Color', 'none');

        hold(inset_ax2, 'on');
        grid(inset_ax2, 'off');

        xmin = min([Lhist; Hhist]);
        xmax = max([Lhist; Hhist]);

        edges = logspace(log10(xmin), log10(xmax), nbins+1);

        histogram(inset_ax2, Lhist, edges, 'Normalization','probability', 'FaceColor',soft_red, ...
        'EdgeColor',soft_red,'FaceAlpha',0.5, 'LineWidth',1);

        histogram(inset_ax2, Hhist, edges, ...
        'Normalization','probability','FaceColor','none', 'EdgeColor',soft_red, 'LineWidth',0.4);  

        set(inset_ax2, 'XScale', 'log');

        ylabel(inset_ax2, 'Probability');

        legend(inset_ax2, 'LRS', 'HRS', ...
            'Location', 'best', ...
            'Color', 'none');

        box(inset_ax2, 'on');

        inset_ax2.XTickLabel = []; %DO not show x-axis numbering

        %inset_ax2.XMinorTick = 'on';
        %inset_ax2.YMinorTick = 'on';
        %inset_ax2.XMinorGrid = 'on';
        %inset_ax2.YMinorGrid = 'on';

    end
end

    %% ---------------- Vset / Vreset stats and plot ----------------
    Vset_valid   = Vset_vec(isfinite(Vset_vec));
    Vreset_valid = Vreset_vec(isfinite(Vreset_vec));

    fprintf('\nFile: %s\n', input_fname);
    for c = 1:numel(Vset_vec)
        fprintf('  cycle %d: Vset=%.6g  Vreset=%.6g  LRS=%.6g (std=%.3g)  HRS=%.6g (std=%.3g)\n', ...
            c, Vset_vec(c), Vreset_vec(c), LRS_vec(c), LRSstd_vec(c), HRS_vec(c), HRSstd_vec(c));
    end

    if ~isempty(Vset_valid) || ~isempty(Vreset_valid)

        Vset_mean = mean(Vset_valid, 'omitnan');
        Vset_std  = std (Vset_valid, 'omitnan');

        Vreset_mean = mean(Vreset_valid, 'omitnan');
        Vreset_std  = std (Vreset_valid, 'omitnan');

        fprintf('  N cycles with valid Vset   = %d\n', numel(Vset_valid));
        fprintf('  Mean Vset   = %.6g V\n', Vset_mean);
        fprintf('  Std  Vset   = %.6g V\n', Vset_std);

        fprintf('  N cycles with valid Vreset = %d\n', numel(Vreset_valid));
        fprintf('  Mean Vreset = %.6g V\n', Vreset_mean);
        fprintf('  Std  Vreset = %.6g V\n', Vreset_std);

        figure;
        hold on; grid on;
        set(gcf,'Units','pixels','Position',[30+2*w 60+h w h])

        plot((1:numel(Vset_vec)).', Vset_vec, 'o', 'LineWidth', 1);
        plot((1:numel(Vreset_vec)).', Vreset_vec, 'o', 'LineWidth', 1);

        xlabel('Cycle #');
        ylabel('Voltage (V)');
        setOptionalTitle(gca, sprintf('%s C%s %s V_{set}, V_{reset} C2C', ...
            batch, chipnum, strrep(folderName, '_', ' ')), useTitleAsName, 'tex');
        legend('V_{set}','V_{reset}','Location','northeast');

        yl = ylim;
        ylim([1.1*yl(1), yl(2)*1.1]);

        xl = xlim;
        xText = xl(1) + 0.55*(xl(2)-xl(1));
        ySpan = yl(2) - yl(1);

        if isfinite(Vset_mean)
            text(xText, Vset_mean + 0.06*ySpan, ...
                sprintf('V_{set}: <V> = %.3g V, \\sigma = %.3g V', Vset_mean, Vset_std), ...
                'HorizontalAlignment','center', ...
                'VerticalAlignment','middle', ...
                'FontWeight','bold');
        end

        if isfinite(Vreset_mean)
            text(xText, Vreset_mean - 0.06*ySpan, ...
                sprintf('V_{reset}: <V> = %.3g V, \\sigma = %.3g V', Vreset_mean, Vreset_std), ...
                'HorizontalAlignment','center', ...
                'VerticalAlignment','middle', ...
                'FontWeight','bold');
        end

        nbinsInset = 15;
        inset_ax3 = axes('Position',[0.67 0.38 0.22 0.24]);
        hold(inset_ax3, 'on');
        grid(inset_ax3, 'on');

        if ~isempty(Vset_valid)
            histogram(inset_ax3, Vset_valid, nbinsInset, ...
                'Normalization','pdf', 'FaceAlpha',0.5);
        end

        if ~isempty(Vreset_valid)
            histogram(inset_ax3, Vreset_valid, nbinsInset, ...
                'Normalization','pdf', 'FaceAlpha',0.5);
        end

        xlabel(inset_ax3, 'Voltage (V)');
        ylabel(inset_ax3, 'PDF');
        legend(inset_ax3, 'V_{set}','V_{reset}','Location','best');

        box(inset_ax3,'on')
        inset_ax3.XMinorTick = 'on';
        inset_ax3.YMinorTick = 'on';
        inset_ax3.XMinorGrid = 'on';
        inset_ax3.YMinorGrid = 'on';

    else
        fprintf('  No valid Vset or Vreset values.\n');
    end

    %% ---------------- Write current file result ----------------
    deviceName = folderName;
    outFile = fullfile(outDir, [deviceName '.csv']);

    T = table( ...
        meanH, ...
        stdH, ...
        gmeanH, ...
        gstdH, ...
        meanL, ...
        stdL, ...
        gmeanL, ...
        gstdL, ...
        numel(cycles), ...
        Vform_out, ...
        mean(Vset_vec,'omitnan'), ...
        std(Vset_vec,'omitnan'), ...
        mean(Vreset_vec,'omitnan'), ...
        std(Vreset_vec,'omitnan'), ...
        nFormingCyclesDetected, ...
        'VariableNames', { ...
            'HRS_mean', ...
            'HRS_std', ...
            'HRS_geomean', ...
            'HRS_geostd', ...
            'LRS_mean', ...
            'LRS_std', ...
            'LRS_geomean', ...
            'LRS_geostd', ...
            'NumCycles', ...
            'Vform', ...
            'Vset_mean', ...
            'Vset_std', ...
            'Vreset_mean', ...
            'Vreset_std', ...
            'NumFormingCycles' ...
        });

    writetable(T, outFile);

    fprintf('Saved device file: %s\n', outFile);
    disp(T)

    saveAllOpenFigures(currentFolder);

    if exportFiguresToCSV
        figureCSVFolder = fullfile(figureCSVRootFolder, inputBase);

        if ~isfolder(figureCSVFolder)
            mkdir(figureCSVFolder);
        end

        exportAllOpenFiguresToCSV(figureCSVFolder);
    end
end

%% ========================================================================
%% Local functions
%% ========================================================================

function [V, I] = readIVdataFlexible(fname)
%READIVDATAFLEXIBLE Robustly read voltage/current data from old and new CSV files.
% Supports files with metadata/comment lines, for example:
%   # Operation: SET_RESET_CYCLES
%   ...
%   V,I
%   0.00,-1.2e-10
% It also supports plain numeric CSV files. The function takes the first two
% numeric values found on each data row as V and I.

fid = fopen(fname, 'r');
if fid < 0
    error('Could not open file: %s', fname);
end
cleanupObj = onCleanup(@() fclose(fid));

V = [];
I = [];
lineNo = 0;

while true
    line = fgetl(fid);
    if ~ischar(line)
        break;
    end

    lineNo = lineNo + 1; %#ok<NASGU>
    line = strtrim(line);

    if isempty(line) || startsWith(line, '#') || startsWith(line, '%') || startsWith(line, '//')
        continue;
    end

    % Remove any trailing inline comments before parsing numbers.
    hashPos = strfind(line, '#');
    pctPos  = strfind(line, '%');
    slashPos = strfind(line, '//');
    cutPos = [hashPos, pctPos, slashPos];
    if ~isempty(cutPos)
        firstCommentPos = min(cutPos);
        if firstCommentPos <= 1
            line = '';
        else
            line = line(1:firstCommentPos-1);
        end
    end

    % Normalize common delimiters to spaces.
    line = strrep(line, ',', ' ');
    line = strrep(line, ';', ' ');
    line = strrep(line, char(9), ' ');

    vals = sscanf(line, '%f');

    % Header rows such as "V,I" or "Voltage,Current" give no numbers and
    % are skipped. Rows with at least two numbers are treated as data.
    if numel(vals) >= 2
        V(end+1,1) = vals(1); %#ok<AGROW>
        I(end+1,1) = vals(2); %#ok<AGROW>
    end
end

if numel(V) < 2
    error('No voltage/current numeric data found in file: %s', fname);
end
end

function setOptionalTitle(ax, titleText, useTitleAsName, interpreter)
if nargin < 4
    interpreter = 'none';
end

if useTitleAsName
    title(ax, titleText, 'Interpreter', interpreter);
else
    title(ax, '');
end
end

function [Vset, dbg] = extractVset_oneCycle_interpFirst(V, I, Vwin, Nq, useLogRInterp, useMoreSmoothing, movmeadianVal, movmeanVal)
V = V(:); I = I(:);

dbg = struct('ok',false,'reason','', ...
    'Vraw',V,'Iraw',I, ...
    'Vq',[],'logRq',[],'dlogRq',[],'k',[]);

m = isfinite(V) & isfinite(I) & (I ~= 0) & (V ~= 0);
V = V(m); I = I(m);
if numel(V) < 8
    Vset = NaN; dbg.reason = 'Too few valid points'; return;
end

dV = diff(V);
upMask = [true; dV >= 0];
Vu = V(upMask);
Iu = I(upMask);
if numel(Vu) < 8
    Vset = NaN; dbg.reason = 'Up-sweep too short'; return;
end

Ru = abs(Vu)./abs(Iu);
[Vu, sidx] = sort(Vu);
Ru = Ru(sidx);

[Vuniq, ~, ic] = unique(Vu);
Runiq = accumarray(ic, Ru, [], @median);
Vu = Vuniq;
Ru = Runiq;

winData = (Vu >= Vwin(1)) & (Vu <= Vwin(2));
if nnz(winData) < 4
    Vset = NaN; dbg.reason = 'Not enough points inside Vwin'; return;
end

Vlo = max(Vwin(1), min(Vu));
Vhi = min(Vwin(2), max(Vu));
if ~(Vhi > Vlo)
    Vset = NaN; dbg.reason = 'Invalid interpolation bounds'; return;
end

Vq = linspace(Vlo, Vhi, Nq).';

if useLogRInterp
    logR  = log10(Ru);
    logRq = interp1(Vu, logR, Vq, 'pchip');
else
    Rq    = interp1(Vu, Ru, Vq, 'pchip');
    logRq = log10(Rq);
end

if useMoreSmoothing
    logRq_s = movmedian(logRq, movmeadianVal, 'Endpoints','shrink');
    logRq_s = movmean(logRq_s, movmeanVal, 'Endpoints','shrink');

    dlogRq = gradient(logRq_s, Vq);
    dlogRq = movmean(dlogRq, 10, 'Endpoints','shrink');
else
    dlogRq = gradient(logRq, Vq);
    dlogRq = movmean(dlogRq, 9, 'Endpoints','shrink');
end

[~, k] = min(dlogRq);
Vset = Vq(k);

dbg.ok = true;
dbg.reason = 'ok';
dbg.Vq = Vq;
dbg.logRq = logRq;
dbg.dlogRq = dlogRq;
dbg.k = k;
end

function [Vreset, dbg] = extractVreset_oneCycle_interpFirst(V, I, Vwin, Nq, useLogRInterp, useMoreSmoothing, movmeadianVal, movmeanVal)
V = V(:); I = I(:);

dbg = struct('ok',false,'reason','', ...
    'Vraw',V,'Iraw',I, ...
    'Vq',[],'logRq',[],'dlogRq',[],'k',[]);

m = isfinite(V) & isfinite(I) & (I ~= 0) & (V ~= 0);
V = V(m); I = I(m);
if numel(V) < 8
    Vreset = NaN; dbg.reason = 'Too few valid points'; return;
end

dV = diff(V);
negMask = [true; dV <= 0];
Vn = V(negMask);
In = I(negMask);
if numel(Vn) < 8
    Vreset = NaN; dbg.reason = 'Negative sweep too short'; return;
end

Rn = abs(Vn)./abs(In);
[Vn, sidx] = sort(Vn);
Rn = Rn(sidx);

[Vuniq, ~, ic] = unique(Vn);
Runiq = accumarray(ic, Rn, [], @median);
Vn = Vuniq;
Rn = Runiq;

Vmin_excl = min(Vn);
winData = (Vn >= Vwin(1)) & (Vn <= Vwin(2)) & (Vn > Vmin_excl);
if nnz(winData) < 4
    Vreset = NaN; dbg.reason = 'Not enough points inside Vwin after excluding most negative endpoint'; return;
end

Vlo = max(Vwin(1), min(Vn(winData)));
Vhi = min(Vwin(2), max(Vn(winData)));
if ~(Vhi > Vlo)
    Vreset = NaN; dbg.reason = 'Invalid interpolation bounds'; return;
end

Vq = linspace(Vlo, Vhi, Nq).';

if useLogRInterp
    logR  = log10(Rn);
    logRq = interp1(Vn, logR, Vq, 'pchip');
else
    Rq    = interp1(Vn, Rn, Vq, 'pchip');
    logRq = log10(Rq);
end

if useMoreSmoothing
    logRq_s = movmedian(logRq, movmeadianVal, 'Endpoints','shrink');
    logRq_s = movmean(logRq_s, movmeanVal, 'Endpoints','shrink');

    dlogRq = gradient(logRq_s, Vq);
    dlogRq = movmean(dlogRq, 10, 'Endpoints','shrink');
else
    dlogRq = gradient(logRq, Vq);
    dlogRq = movmean(dlogRq, 9, 'Endpoints','shrink');
end

[~, k] = min(dlogRq);
Vreset = Vq(k);

dbg.ok = true;
dbg.reason = 'ok';
dbg.Vq = Vq;
dbg.logRq = logRq;
dbg.dlogRq = dlogRq;
dbg.k = k;
end

function cycles = splitCycles_0pos0neg0(V, V0tol, VposMin, VnegMin)
V = V(:);

is0 = abs(V) <= V0tol;
d  = diff([false; is0; false]);
starts = find(d== 1);
ends   = find(d==-1) - 1;

z = round((starts + ends)/2);

cycles = struct('i0',{},'i1',{},'i2',{});
if numel(z) < 3, return; end

c = 0;
j = 1;
while j <= numel(z)-2
    i0 = z(j);
    i1 = z(j+1);
    i2 = z(j+2);

    if ~(i0 < i1 && i1 < i2)
        j = j + 1;
        continue;
    end

    segPos = V(i0:i1);
    segNeg = V(i1:i2);

    hasPos = max(segPos) >= VposMin;
    hasNeg = min(segNeg) <= -VnegMin;

    if hasPos && hasNeg
        c = c + 1;
        cycles(c).i0 = i0;
        cycles(c).i1 = i1;
        cycles(c).i2 = i2;
        j = j + 2;
    else
        j = j + 1;
    end
end
end

function cycles = splitCycles_forming(V, V0tol, VposMin, VnegMin)
cycles = splitCycles_0pos0neg0(V, V0tol, VposMin, VnegMin);

if isempty(cycles)
    cycles = splitCycles_0pos0(V, V0tol, VposMin);
end
end

function cycles = splitCycles_0pos0(V, V0tol, VposMin)
V = V(:);

is0 = abs(V) <= V0tol;
d  = diff([false; is0; false]);
starts = find(d == 1);
ends   = find(d == -1) - 1;

z = round((starts + ends)/2);

cycles = struct('i0',{},'i1',{});
if numel(z) < 2, return; end

c = 0;
j = 1;

while j <= numel(z)-1
    i0 = z(j);
    i1 = z(j+1);

    if ~(i0 < i1)
        j = j + 1;
        continue;
    end

    segPos = V(i0:i1);
    hasPos = max(segPos) >= VposMin;

    if hasPos
        c = c + 1;
        cycles(c).i0 = i0;
        cycles(c).i1 = i1;
        j = j + 1;
    else
        j = j + 1;
    end
end
end