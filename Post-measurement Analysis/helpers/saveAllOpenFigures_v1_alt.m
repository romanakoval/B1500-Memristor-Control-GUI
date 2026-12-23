function saveAllOpenFigures_v1_alt(outputFolder)
% saveAllOpenFigures_v1_alt(outputFolder)
%
% Fast/stable alternative to exportgraphics-based figure saving.
% Saves all currently open normal MATLAB figures using settings stored by
% setupAutoFigureSave(). If outputFolder is passed, it overrides cfg.outputFolder.
%
% This version avoids exportgraphics because exportgraphics can hang on
% complex figures with transparency, many patch objects, legends/insets, or
% log axes. It uses print(...,'-dpng',...) for PNG and savefig for FIG.

    cfg = getappdata(groot, 'AutoFigureSaveConfig');
    if isempty(cfg)
        cfg.resolution     = 300;
        cfg.useTitleAsName = true;
        cfg.format         = 'png';
        cfg.overwrite      = true;
        cfg.outputFolder   = '';
        cfg.savePNG        = true;
        cfg.saveFIG        = false;
    end

    if nargin >= 1 && ~isempty(outputFolder)
        cfg.outputFolder = outputFolder;
    end

    if ~isfield(cfg,'resolution') || isempty(cfg.resolution)
        cfg.resolution = 300;
    end
    if ~isfield(cfg,'useTitleAsName') || isempty(cfg.useTitleAsName)
        cfg.useTitleAsName = true;
    end
    if ~isfield(cfg,'outputFolder')
        cfg.outputFolder = '';
    end
    if ~isfield(cfg,'savePNG')
        cfg.savePNG = true;
    end
    if ~isfield(cfg,'saveFIG')
        cfg.saveFIG = false;
    end

    figs = findobj(groot, 'Type', 'figure');

    if isempty(figs)
        fprintf('No open figures to save.\n');
        return;
    end

    figNums = inf(numel(figs), 1);
    for k = 1:numel(figs)
        try
            n = get(figs(k), 'Number');
            if isnumeric(n) && isscalar(n) && isfinite(n)
                figNums(k) = n;
            end
        catch
        end
    end

    [~, idx] = sort(figNums);
    figs = figs(idx);

    if ~isempty(cfg.outputFolder)
        outDir = cfg.outputFolder;
    else
        outDir = localGetProgramFolder();
    end

    if ~exist(outDir,'dir')
        mkdir(outDir);
    end

    for k = 1:numel(figs)
        fig = figs(k);
        if ~isvalid(fig)
            continue;
        end

        baseName = localBuildFileName(fig, k, cfg);

        % Make figure saving more deterministic and faster.
        try
            set(fig, 'Color', 'w');
            set(fig, 'InvertHardcopy', 'off');
            set(fig, 'Renderer', 'opengl');
        catch
        end

        drawnow limitrate nocallbacks;

        if cfg.savePNG
            pngPath = fullfile(outDir, [baseName '.png']);
            try
                print(fig, pngPath, '-dpng', sprintf('-r%d', cfg.resolution));
                fprintf('Saved PNG: %s\n', pngPath);
            catch ME
                warning('saveAllOpenFigures_v1_alt:PNGFailed', ...
                    'Could not save PNG "%s": %s', pngPath, ME.message);
            end
        end

        if cfg.saveFIG
            figPath = fullfile(outDir, [baseName '.fig']);
            try
                savefig(fig, figPath);
                fprintf('Saved FIG: %s\n', figPath);
            catch ME
                warning('saveAllOpenFigures_v1_alt:FIGFailed', ...
                    'Could not save FIG "%s": %s', figPath, ME.message);
            end
        end
    end
end

function outDir = localGetProgramFolder()
    outDir = pwd;
    try
        st = dbstack('-completenames');
        for k = numel(st):-1:1
            f = st(k).file;
            if ~isempty(f) && isfile(f)
                [folder, name, ~] = fileparts(f);
                if ~ismember(name, {'saveAllOpenFigures_v1_alt', 'saveAllOpenFigures', 'setupAutoFigureSave'})
                    outDir = folder;
                    return;
                end
            end
        end
    catch
    end
end

function baseName = localBuildFileName(fig, index, cfg)
    if cfg.useTitleAsName
        titleText = localGetBestTitle(fig);
        if ~isempty(titleText)
            baseName = localSanitizeFileName(titleText);
            return;
        end
    end
    baseName = sprintf('Figure_%d', index);
end

function txt = localGetBestTitle(fig)
    txt = '';
    try
        ax = findobj(fig, 'Type', 'axes');
    catch
        return;
    end
    if isempty(ax)
        return;
    end

    ax = flipud(ax(:));
    for k = 1:numel(ax)
        try
            tObj = get(ax(k), 'Title');
            t = get(tObj, 'String');
            if iscell(t)
                t = strjoin(t, ' ');
            end
            if isstring(t)
                t = char(t);
            end
            if ischar(t) && ~isempty(strtrim(t))
                txt = strtrim(t);
                return;
            end
        catch
        end
    end
end

function s = localSanitizeFileName(s)
    if isstring(s)
        s = char(s);
    end

    s = regexprep(s, '[<>:"/\\|?*\x00-\x1F]', '_');
    s = regexprep(s, '\s+', '_');
    s = regexprep(s, '_+', '_');
    s = regexprep(s, '^_+|_+$', '');
    s = strtrim(s);

    if isempty(s)
        s = 'Figure';
    end
end
