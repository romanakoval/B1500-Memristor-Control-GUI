function setupAutoFigureSave(resolution, useTitleAsName)
% setupAutoFigureSave(resolution, useTitleAsName)
%
% Stores settings for later saving of all open figures.
%
% Inputs:
%   resolution      - export resolution in dpi, e.g. 300
%   useTitleAsName  - true  -> use axes title as filename if available
%                     false -> use Figure_1, Figure_2, ...
%
% Files are overwritten if they already exist.

    if nargin < 1 || isempty(resolution)
        resolution = 300;
    end

    if nargin < 2 || isempty(useTitleAsName)
        useTitleAsName = true;
    end

    cfg.resolution     = resolution;
    cfg.useTitleAsName = logical(useTitleAsName);
    cfg.format         = 'png';
    cfg.overwrite      = true;

    setappdata(groot, 'AutoFigureSaveConfig', cfg);

    fprintf('Figure save setup stored: resolution=%d dpi, useTitleAsName=%d\n', ...
        cfg.resolution, cfg.useTitleAsName);
end