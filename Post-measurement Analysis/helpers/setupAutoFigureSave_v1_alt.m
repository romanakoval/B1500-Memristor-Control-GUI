function setupAutoFigureSave_v1_alt(resolution, useTitleAsName, outputFolder, savePNG, saveFIG)
% setupAutoFigureSave_v1_alt(resolution, useTitleAsName, outputFolder, savePNG, saveFIG)
%
% Stores settings for saveAllOpenFigures_v1_alt().

    if nargin < 1 || isempty(resolution)
        resolution = 300;
    end
    if nargin < 2 || isempty(useTitleAsName)
        useTitleAsName = true;
    end
    if nargin < 3 || isempty(outputFolder)
        outputFolder = '';
    end
    if nargin < 4 || isempty(savePNG)
        savePNG = true;
    end
    if nargin < 5 || isempty(saveFIG)
        saveFIG = false;
    end

    cfg.resolution     = resolution;
    cfg.useTitleAsName = logical(useTitleAsName);
    cfg.outputFolder   = outputFolder;
    cfg.savePNG        = logical(savePNG);
    cfg.saveFIG        = logical(saveFIG);
    cfg.format         = 'png';
    cfg.overwrite      = true;

    setappdata(groot, 'AutoFigureSaveConfig', cfg);

    fprintf('Fast figure save setup stored: resolution=%d dpi, outputFolder=%s, savePNG=%d, saveFIG=%d\n', ...
        cfg.resolution, string(cfg.outputFolder), cfg.savePNG, cfg.saveFIG);
end
