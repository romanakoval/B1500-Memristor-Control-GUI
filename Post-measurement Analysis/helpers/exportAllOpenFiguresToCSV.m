function exportAllOpenFiguresToCSV(outputFolder)
%EXPORTALLOPENFIGURESTOCSV Export plotted data from every open figure.
%
%   exportAllOpenFiguresToCSV(outputFolder)
%
% Creates one CSV file per open MATLAB figure. Each CSV uses a long-table
% format so figures with multiple axes and multiple series can be recreated.
%
% Supported graphics:
%   - Line objects produced by plot, semilogy, semilogx and loglog
%   - ErrorBar objects
%   - Histogram objects
%   - Scatter objects
%   - Bar objects
%   - Patch objects whose XData/YData describe plotted polygons
%
% Metadata stored on every row:
%   FigureName, AxesIndex, AxesTitle, XLabel, YLabel, XScale, YScale,
%   SeriesIndex, SeriesName, PlotType, PointIndex
%
% Numeric columns:
%   X, Y, XNegativeDelta, XPositiveDelta,
%   YNegativeDelta, YPositiveDelta,
%   BinLeft, BinRight, BinValue
%
% Notes:
%   - Units are preserved through axis-label text, for example Voltage (V).
%   - Insets are exported as separate AxesIndex values.
%   - Legends, text annotations and colorbars are not exported as data.
%   - NaN is used for numeric fields that do not apply to a particular row.

    if nargin < 1 || strlength(string(outputFolder)) == 0
        outputFolder = fullfile(pwd, 'Figure_CSV');
    end

    outputFolder = char(outputFolder);

    if ~isfolder(outputFolder)
        mkdir(outputFolder);
    end

    figs = findall(groot, 'Type', 'figure');

    if isempty(figs)
        warning('exportAllOpenFiguresToCSV:NoFigures', ...
            'No open figures were found.');
        return;
    end

    % Export figures in creation-number order where possible.
    figNumbers = nan(size(figs));
    for i = 1:numel(figs)
        try
            figNumbers(i) = figs(i).Number;
        catch
            figNumbers(i) = i;
        end
    end
    [~, order] = sort(figNumbers);
    figs = figs(order);

    for iFig = 1:numel(figs)
        fig = figs(iFig);

        figName = string(fig.Name);
        if strlength(strtrim(figName)) == 0
            figName = "Figure_" + string(iFig);
        end

        figFileBase = makeSafeFileName(figName);
        csvPath = makeUniquePath(fullfile(outputFolder, figFileBase + ".csv"));

        axesList = findall(fig, 'Type', 'axes');
        axesList = flipud(axesList(:));

        % Remove colorbar axes and legend-associated axes.
        keepAxes = true(size(axesList));
        for ia = 1:numel(axesList)
            tag = string(axesList(ia).Tag);
            if strcmpi(tag, 'Colorbar') || strcmpi(tag, 'legend')
                keepAxes(ia) = false;
            end
        end
        axesList = axesList(keepAxes);

        tables = cell(0,1);

        for iAx = 1:numel(axesList)
            ax = axesList(iAx);

            axesTitle = getTextString(ax.Title);
            xLabel = getTextString(ax.XLabel);
            yLabel = getTextString(ax.YLabel);
            xScale = string(ax.XScale);
            yScale = string(ax.YScale);

            children = flipud(ax.Children(:));
            seriesCounter = 0;

            for iChild = 1:numel(children)
                obj = children(iChild);

                if ~isgraphics(obj)
                    continue;
                end

                objType = string(obj.Type);

                % Skip non-data graphics.
                if any(strcmpi(objType, ["text","legend","constantline"]))
                    continue;
                end

                seriesCounter = seriesCounter + 1;
                seriesName = getSeriesName(obj, seriesCounter);

                Tobj = graphicsObjectToTable( ...
                    obj, figName, iAx, axesTitle, xLabel, yLabel, ...
                    xScale, yScale, seriesCounter, seriesName);

                if ~isempty(Tobj)
                    tables{end+1,1} = Tobj; %#ok<AGROW>
                end
            end
        end

        if isempty(tables)
            warning('exportAllOpenFiguresToCSV:NoData', ...
                'No supported plotted data found in figure "%s".', figName);
            continue;
        end

        Tout = vertcat(tables{:});
        writetable(Tout, csvPath);

        fprintf('Exported figure data CSV:\n%s\n', csvPath);
    end
end


function T = graphicsObjectToTable(obj, figName, axesIndex, axesTitle, ...
    xLabel, yLabel, xScale, yScale, seriesIndex, seriesName)

    T = table();
    objType = lower(string(obj.Type));

    switch objType
        case "line"
            x = columnVector(obj.XData);
            y = columnVector(obj.YData);
            n = min(numel(x), numel(y));
            x = x(1:n);
            y = y(1:n);

            T = makePointTable(figName, axesIndex, axesTitle, xLabel, yLabel, ...
                xScale, yScale, seriesIndex, seriesName, "line", x, y);

        case "scatter"
            x = columnVector(obj.XData);
            y = columnVector(obj.YData);
            n = min(numel(x), numel(y));
            x = x(1:n);
            y = y(1:n);

            T = makePointTable(figName, axesIndex, axesTitle, xLabel, yLabel, ...
                xScale, yScale, seriesIndex, seriesName, "scatter", x, y);

        case "errorbar"
            x = columnVector(obj.XData);
            y = columnVector(obj.YData);
            n = min(numel(x), numel(y));
            x = x(1:n);
            y = y(1:n);

            xNeg = getNumericProperty(obj, 'XNegativeDelta', n);
            xPos = getNumericProperty(obj, 'XPositiveDelta', n);
            yNeg = getNumericProperty(obj, 'YNegativeDelta', n);
            yPos = getNumericProperty(obj, 'YPositiveDelta', n);

            T = makePointTable(figName, axesIndex, axesTitle, xLabel, yLabel, ...
                xScale, yScale, seriesIndex, seriesName, "errorbar", x, y, ...
                xNeg, xPos, yNeg, yPos);

        case "histogram"
            edges = columnVector(obj.BinEdges);
            values = columnVector(obj.Values);

            n = min(numel(values), max(numel(edges)-1, 0));
            if n == 0
                return;
            end

            binLeft = edges(1:n);
            binRight = edges(2:n+1);
            binValue = values(1:n);
            xCenter = 0.5 .* (binLeft + binRight);

            if strcmpi(string(obj.Parent.XScale), "log") && all(binLeft > 0) && all(binRight > 0)
                xCenter = sqrt(binLeft .* binRight);
            end

            T = makePointTable(figName, axesIndex, axesTitle, xLabel, yLabel, ...
                xScale, yScale, seriesIndex, seriesName, "histogram", ...
                xCenter, binValue);

            T.BinLeft = binLeft;
            T.BinRight = binRight;
            T.BinValue = binValue;

        case "bar"
            x = columnVector(obj.XData);
            y = columnVector(obj.YData);
            n = min(numel(x), numel(y));
            x = x(1:n);
            y = y(1:n);

            T = makePointTable(figName, axesIndex, axesTitle, xLabel, yLabel, ...
                xScale, yScale, seriesIndex, seriesName, "bar", x, y);

        case "patch"
            x = columnVector(obj.XData);
            y = columnVector(obj.YData);

            n = min(numel(x), numel(y));
            if n == 0
                return;
            end

            x = x(1:n);
            y = y(1:n);

            T = makePointTable(figName, axesIndex, axesTitle, xLabel, yLabel, ...
                xScale, yScale, seriesIndex, seriesName, "patch", x, y);

        otherwise
            % Unsupported graphic type: return empty.
            return;
    end
end


function T = makePointTable(figName, axesIndex, axesTitle, xLabel, yLabel, ...
    xScale, yScale, seriesIndex, seriesName, plotType, x, y, ...
    xNeg, xPos, yNeg, yPos)

    n = min(numel(x), numel(y));
    x = columnVector(x);
    y = columnVector(y);
    x = x(1:n);
    y = y(1:n);

    if nargin < 15 || isempty(xNeg), xNeg = nan(n,1); end
    if nargin < 16 || isempty(xPos), xPos = nan(n,1); end
    if nargin < 17 || isempty(yNeg), yNeg = nan(n,1); end
    if nargin < 18 || isempty(yPos), yPos = nan(n,1); end

    xNeg = fitLength(xNeg, n);
    xPos = fitLength(xPos, n);
    yNeg = fitLength(yNeg, n);
    yPos = fitLength(yPos, n);

    T = table( ...
        repmat(string(figName), n, 1), ...
        repmat(double(axesIndex), n, 1), ...
        repmat(string(axesTitle), n, 1), ...
        repmat(string(xLabel), n, 1), ...
        repmat(string(yLabel), n, 1), ...
        repmat(string(xScale), n, 1), ...
        repmat(string(yScale), n, 1), ...
        repmat(double(seriesIndex), n, 1), ...
        repmat(string(seriesName), n, 1), ...
        repmat(string(plotType), n, 1), ...
        (1:n).', ...
        x, y, ...
        xNeg, xPos, yNeg, yPos, ...
        nan(n,1), nan(n,1), nan(n,1), ...
        'VariableNames', { ...
            'FigureName', ...
            'AxesIndex', ...
            'AxesTitle', ...
            'XLabel', ...
            'YLabel', ...
            'XScale', ...
            'YScale', ...
            'SeriesIndex', ...
            'SeriesName', ...
            'PlotType', ...
            'PointIndex', ...
            'X', ...
            'Y', ...
            'XNegativeDelta', ...
            'XPositiveDelta', ...
            'YNegativeDelta', ...
            'YPositiveDelta', ...
            'BinLeft', ...
            'BinRight', ...
            'BinValue' ...
        });
end


function value = getTextString(textObj)
    value = "";

    if isempty(textObj) || ~isgraphics(textObj)
        return;
    end

    try
        s = textObj.String;
        if iscell(s)
            value = strjoin(string(s), " ");
        else
            value = strjoin(string(s), " ");
        end
    catch
        value = "";
    end
end


function name = getSeriesName(obj, seriesIndex)
    name = "";

    try
        name = string(obj.DisplayName);
    catch
    end

    if strlength(strtrim(name)) == 0
        name = string(obj.Type) + "_" + string(seriesIndex);
    end
end


function v = getNumericProperty(obj, propertyName, n)
    v = nan(n,1);

    try
        if isprop(obj, propertyName)
            raw = obj.(propertyName);
            if ~isempty(raw)
                v = fitLength(raw, n);
            end
        end
    catch
        v = nan(n,1);
    end
end


function v = fitLength(v, n)
    v = columnVector(v);

    if isempty(v)
        v = nan(n,1);
    elseif isscalar(v)
        v = repmat(v, n, 1);
    elseif numel(v) < n
        v(end+1:n,1) = NaN;
    else
        v = v(1:n);
    end
end


function v = columnVector(v)
    if isempty(v)
        v = [];
        return;
    end

    v = double(v(:));
end


function safeName = makeSafeFileName(name)
    safeName = string(name);
    safeName = regexprep(safeName, '[<>:"/\\|?*]', '_');
    safeName = regexprep(safeName, '\s+', '_');
    safeName = regexprep(safeName, '_+', '_');
    safeName = strip(safeName, '_');

    if strlength(safeName) == 0
        safeName = "Figure";
    end
end


function uniquePath = makeUniquePath(pathIn)
    uniquePath = string(pathIn);

    if ~isfile(uniquePath)
        return;
    end

    [folder, base, ext] = fileparts(uniquePath);
    counter = 2;

    while true
        candidate = fullfile(folder, base + "_" + string(counter) + ext);
        if ~isfile(candidate)
            uniquePath = candidate;
            return;
        end
        counter = counter + 1;
    end
end
