function saveAllOpenFigures(outputFolder)
% saveAllOpenFigures(outputFolder) — outputFolder is optional.
%
% Saves all currently open normal MATLAB figures using the configuration from
% setupAutoFigureSave().
%
% Saves in outputFolder when supplied; otherwise in the calling program folder if possible,
% otherwise in the current working directory.
%
% Overwrites existing files.
% Exports the full figure, so inset axes, legends, annotations, etc. are kept.
%
% Notes:
%   - This version avoids arrayfun(@(f) f.Number, figs), because some
%     graphics/UI figures can return non-scalar or unsupported Number values.
%   - Uses findobj instead of findall to avoid hidden/internal graphics handles.
%   - Skips invalid or unsupported figure handles safely.

    cfg = getappdata(groot, 'AutoFigureSaveConfig');
    if isempty(cfg)
        cfg.resolution     = 300;
        cfg.useTitleAsName = true;
        cfg.format         = 'png';
        cfg.overwrite      = true;
    end

    % Get only visible/normal MATLAB figure handles.
    % This is safer than findall(groot, 'Type', 'figure'), which may also
    % return hidden/internal/UI-related handles depending on MATLAB state.
    figs = findobj(groot, 'Type', 'figure');

    if isempty(figs)
        fprintf('No open figures to save.\n');
        return;
    end

    % Sort by figure number for predictable ordering, without arrayfun.
    figNums = inf(numel(figs), 1);

    for k = 1:numel(figs)
        try
            n = get(figs(k), 'Number');

            if isnumeric(n) && isscalar(n) && isfinite(n)
                figNums(k) = n;
            else
                figNums(k) = inf;
            end
        catch
            figNums(k) = inf;
        end
    end

    [~, idx] = sort(figNums);
    figs = figs(idx);

    if nargin >= 1 && ~isempty(outputFolder)
        outDir = outputFolder;
        if ~isfolder(outDir), mkdir(outDir); end
    else
        outDir = localGetProgramFolder();
    end

    for k = 1:numel(figs)
        fig = figs(k);

        if ~isvalid(fig)
            continue;
        end

        fileName = localBuildFileName(fig, k, cfg);
        filePath = fullfile(outDir, [fileName '.' cfg.format]);

        try
            % drawnow limitrate is less likely to stall than plain drawnow.
            drawnow limitrate;

            exportgraphics(fig, filePath, 'Resolution', cfg.resolution);
            fprintf('Saved figure: %s\n', filePath);
        catch ME1
            % Fallback: saveas is less strict and sometimes succeeds when
            % exportgraphics fails or stalls on complex figures.
            try
                saveas(fig, filePath);
                fprintf('Saved figure using saveas fallback: %s\n', filePath);
            catch ME2
                warning('saveAllOpenFigures:ExportFailed', ...
                    'Could not save figure "%s". exportgraphics: %s | saveas: %s', ...
                    filePath, ME1.message, ME2.message);
            end
        end
    end
end

function outDir = localGetProgramFolder()
% Try to get folder of calling script/function.
% Fall back to pwd.

    outDir = pwd;

    try
        st = dbstack('-completenames');

        for k = numel(st):-1:1
            f = st(k).file;
            if ~isempty(f) && isfile(f)
                [folder, name, ~] = fileparts(f);
                if ~ismember(name, {'saveAllOpenFigures', 'setupAutoFigureSave'})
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
% Returns first non-empty axes title found.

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
