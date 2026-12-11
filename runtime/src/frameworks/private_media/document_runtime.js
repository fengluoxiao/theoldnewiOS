/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
/* Common XML DOM and document navigation; no application/version exceptions. */
(function (g) {
    'use strict';
    var revision = 1, sequence = 0, nodes = new Map(), ids = new WeakMap();
    function changed() { revision++; }
    function nodeID(node) {
        if (!ids.has(node)) { ids.set(node, ++sequence); nodes.set(sequence, new WeakRef(node)); }
        return ids.get(node);
    }
    function Event(type, options) {
        options = options || {}; this.type = String(type); this.bubbles = !!options.bubbles;
        this.cancelable = !!options.cancelable; this.detail = options.detail;
        this.defaultPrevented = false; this.target = null; this.currentTarget = null;
        this.eventPhase = 0; this.timeStamp = Date.now();
    }
    Event.prototype.preventDefault = function () { if (this.cancelable) this.defaultPrevented = true; };
    Event.prototype.stopPropagation = function () { this._stopped = true; };
    Event.prototype.stopImmediatePropagation = function () { this._immediate = this._stopped = true; };
    Event.prototype.initEvent = function (type, bubbles, cancelable) { this.type = type; this.bubbles = bubbles; this.cancelable = cancelable; };
    function listeners(target) {
        if (!Object.prototype.hasOwnProperty.call(target, '_onListeners')) Object.defineProperty(target, '_onListeners', {value: {}});
        return target._onListeners;
    }
    function add(type, callback, options) {
        if (!callback) return;
        var capture = typeof options === 'boolean' ? options : !!(options && options.capture);
        var list = listeners(this)[type] || (listeners(this)[type] = []);
        if (!list.some(function (l) { return l.callback === callback && l.capture === capture; }))
            list.push({callback: callback, capture: capture, once: !!(options && options.once)});
    }
    function remove(type, callback, options) {
        var capture = typeof options === 'boolean' ? options : !!(options && options.capture);
        var all = listeners(this); all[type] = (all[type] || []).filter(function (l) { return l.callback !== callback || l.capture !== capture; });
    }
    function dispatch(event) {
        if (!event || !event.type) throw new TypeError('Event type is required');
        event.target = this; event._stopped = event._immediate = false;
        var path = [], node = this.parentNode;
        while (node) { path.push(node); node = node.parentNode; }
        function invoke(target, capture, phase) {
            event.currentTarget = target; event.eventPhase = phase;
            (listeners(target)[event.type] || []).slice().forEach(function (listener) {
                if (listener.capture !== capture || event._immediate) return;
                if (listener.once) remove.call(target, event.type, listener.callback, capture);
                if (typeof listener.callback === 'function') listener.callback.call(target, event);
                else if (listener.callback && listener.callback.handleEvent) listener.callback.handleEvent(event);
            });
        }
        for (var i = path.length - 1; i >= 0 && !event._stopped; i--) invoke(path[i], true, 1);
        if (!event._stopped) { invoke(this, true, 2); if (!event._immediate) invoke(this, false, 2); }
        if (event.bubbles) for (var j = 0; j < path.length && !event._stopped; j++) invoke(path[j], false, 3);
        event.currentTarget = null; event.eventPhase = 0; changed(); return !event.defaultPrevented;
    }
    [ONDOM.Node.prototype].forEach(function (prototype) {
        prototype.addEventListener = add; prototype.removeEventListener = remove; prototype.dispatchEvent = dispatch;
    });
    [ONDOM.Node.prototype, ONDOM.Element.prototype, ONDOM.CharacterData.prototype].forEach(function (prototype) {
        ['appendChild', 'insertBefore', 'removeChild', 'replaceChild', 'setAttribute', 'removeAttribute', 'setAttributeNS', 'removeAttributeNS', 'appendData', 'deleteData', 'insertData', 'replaceData'].forEach(function (name) {
            if (!Object.prototype.hasOwnProperty.call(prototype, name)) return;
            var original = prototype[name];
            prototype[name] = function () { var result = original.apply(this, arguments); changed(); return result; };
        });
    });
    ONDOM.Document.prototype.adoptNode = function (node) {
        if (node.nodeType === 9 || node.nodeType === 10) throw new ONDOM.DOMException('Unsupported adoption', 'NotSupportedError');
        if (node.parentNode) node.parentNode.removeChild(node);
        var document = this;
        function adopt(current) {
            current.ownerDocument = document;
            if (current.attributes) for (var i = 0; i < current.attributes.length; i++) current.attributes.item(i).ownerDocument = document;
            for (var child = current.firstChild; child; child = child.nextSibling) adopt(child);
        }
        adopt(node); changed(); return node;
    };
    ONDOM.Document.prototype.createEvent = function () { return new Event(''); };
    g.Event = Event; g.CustomEvent = Event; g.DOMParser = ONDOM.DOMParser; g.XMLSerializer = ONDOM.XMLSerializer;
    g.DOMImplementationRegistry = {getDOMImplementation: function () {
        var implementation = new ONDOM.DOMImplementation();
        implementation.createLSSerializer = function () { return {writeToString: function (node) { return new ONDOM.XMLSerializer().serializeToString(node); }}; };
        return implementation;
    }};
    function docOf(node) { return node.nodeType === 9 ? node : node.ownerDocument; }
    function announce(node, type) { if (node && node.dispatchEvent) node.dispatchEvent(new Event(type)); }
    function NavigationDocument() { this._documents = []; }
    Object.defineProperty(NavigationDocument.prototype, 'documents', {get: function () { return this._documents.slice(); }});
    Object.defineProperty(NavigationDocument.prototype, 'topDocument', {get: function () { return this._documents[this._documents.length - 1] || null; }});
    NavigationDocument.prototype.pushDocument = function (document) {
        if (!document || !document.nodeType) throw new TypeError('A document is required');
        var previous = this.topDocument; if (previous) announce(previous, 'disappear');
        docOf(document).navigationDocument = this; this._documents.push(document);
        announce(document, 'load'); announce(document, 'appear'); changed();
    };
    NavigationDocument.prototype.popDocument = function () {
        var removed = this._documents.pop(); if (!removed) return null;
        announce(removed, 'disappear'); announce(removed, 'unload');
        if (this.topDocument) announce(this.topDocument, 'appear'); changed(); return removed;
    };
    NavigationDocument.prototype.popToRootDocument = function () { while (this._documents.length > 1) this.popDocument(); };
    NavigationDocument.prototype.clear = function () { while (this._documents.length) this.popDocument(); };
    NavigationDocument.prototype.popToDocument = function (document) {
        if (this._documents.indexOf(document) < 0) throw new Error('Document is not on the navigation stack');
        while (this.topDocument !== document) this.popDocument();
    };
    NavigationDocument.prototype.replaceDocument = function (document, old) {
        var index = this._documents.indexOf(old); if (index < 0) throw new Error('Document is not on the navigation stack');
        announce(old, 'disappear'); announce(old, 'unload'); this._documents[index] = document;
        docOf(document).navigationDocument = this; announce(document, 'load'); announce(document, 'appear'); changed();
    };
    g.navigationDocument = new NavigationDocument(); g.modal = new NavigationDocument();
    var tabs = [], selected = null;
    g.TabBar = {};
    Object.defineProperty(g.TabBar, 'tabs', {get: function () { return tabs.slice(); }, set: function (value) {
        if (!Array.isArray(value)) throw new TypeError('Tab list must be an array');
        tabs = value.slice(); tabs.forEach(function (tab) { if (!tab.navigationDocument) tab.navigationDocument = new NavigationDocument(); });
        if (tabs.indexOf(selected) < 0) selected = tabs[0] || null;
        if (typeof g.TabBar.onReload === 'function') g.TabBar.onReload(); changed();
    }});
    Object.defineProperty(g.TabBar, 'selectedTab', {get: function () { return selected; }, set: function (tab) {
        if (tabs.indexOf(tab) < 0) throw new Error('Selected tab is not in the tab list');
        selected = tab;
        if (typeof g.TabBar.onSelect === 'function') g.TabBar.onSelect();
        if (!tab.navigationDocument.topDocument && typeof g.TabBar.onNeedsContent === 'function') g.TabBar.onNeedsContent({detail: {tab: tab}});
        changed();
    }});
    var sheets = new WeakMap(), styles = new WeakMap();
    function declarations(source) {
        var result = {};
        source.split(';').forEach(function (part) { var colon = part.indexOf(':'); if (colon > 0) result[part.slice(0, colon).trim().toLowerCase()] = part.slice(colon + 1).replace(/\s*!important\s*$/, '').trim(); });
        return result;
    }
    function mediaMatches(query) {
        var screen = g.Settings && g.Settings.Screen || {}, width = screen.width || 0, height = screen.height || 0;
        return query.split(',').some(function (alternative) {
            var matches = true;
            var rest = alternative.replace(/\(\s*(min-width|max-width|min-height|max-height|orientation)\s*:\s*([^)]*)\)/g, function (_, property, value) {
                if (property === 'orientation') matches = matches && (value.trim() === (width > height ? 'landscape' : 'portrait'));
                else { var number = parseFloat(value), actual = property.indexOf('width') >= 0 ? width : height; matches = matches && (property.indexOf('min-') === 0 ? actual >= number : actual <= number); }
                return '';
            });
            return matches && !rest.replace(/\b(?:screen|all|only|and)\b/g, '').trim();
        });
    }
    function parseRules(source, output) {
        source = source.replace(/\/\*[\s\S]*?\*\//g, ''); var cursor = 0;
        while (cursor < source.length) {
            var open = source.indexOf('{', cursor); if (open < 0) break;
            var depth = 1, end = open + 1; while (end < source.length && depth) { if (source[end] === '{') depth++; if (source[end] === '}') depth--; end++; }
            if (depth) break;
            var selector = source.slice(cursor, open).trim(), body = source.slice(open + 1, end - 1); cursor = end;
            if (selector.indexOf('@media') === 0) { if (mediaMatches(selector.slice(6))) parseRules(body, output); continue; }
            if (selector[0] === '@') continue;
            selector.split(',').forEach(function (item) {
                item = item.trim(); if (!item) return;
                output.push({selector: item, value: declarations(body), specificity: (item.match(/#/g) || []).length * 100 + (item.match(/[.\[:]/g) || []).length * 10 + (item.match(/(?:^|[\s>])[A-Za-z]/g) || []).length});
            });
        }
    }
    function matchesSimple(node, selector) {
        if (!node || node.nodeType !== 1) return false;
        var okay = true, tag = selector.match(/^(\*|[\w-]+)/);
        if (tag && tag[1] !== '*' && node.nodeName.toLowerCase() !== tag[1].toLowerCase()) return false;
        selector = selector.slice(tag ? tag[0].length : 0);
        selector = selector.replace(/([.#])([\w-]+)|\[([\w-]+)(?:\s*=\s*["']?([^\]"']*)["']?)?\]|:(first-child|last-child|disabled|enabled)/g, function (_, prefix, value, attribute, expected, pseudo) {
            if (prefix === '#') okay = okay && node.getAttribute('id') === value;
            else if (prefix === '.') okay = okay && (' ' + (node.getAttribute('class') || '').replace(/\s+/g, ' ') + ' ').indexOf(' ' + value + ' ') >= 0;
            else if (attribute) okay = okay && node.hasAttribute(attribute) && (expected === undefined || node.getAttribute(attribute) === expected);
            else if (pseudo === 'disabled') okay = okay && /^(true|1|yes)$/.test(node.getAttribute('disabled') || '');
            else if (pseudo === 'enabled') okay = okay && !/^(true|1|yes)$/.test(node.getAttribute('disabled') || '');
            else { var siblings = Array.prototype.filter.call(node.parentNode ? node.parentNode.childNodes : [], function (child) { return child.nodeType === 1; }); okay = okay && node === siblings[pseudo === 'first-child' ? 0 : siblings.length - 1]; }
            return '';
        });
        return okay && !selector.trim();
    }
    function matchesSelector(node, selector) {
        var tokens = selector.replace(/\s*>\s*/g, ' > ').trim().split(/\s+/), index = tokens.length - 1;
        if (!matchesSimple(node, tokens[index--])) return false;
        while (index >= 0) {
            if (tokens[index] === '>') { index--; node = node.parentNode; if (!matchesSimple(node, tokens[index--])) return false; }
            else { var wanted = tokens[index--]; do { node = node.parentNode; } while (node && !matchesSimple(node, wanted)); if (!node) return false; }
        }
        return true;
    }
    function computedStyle(node) {
        if (node.nodeType !== 1) return node.parentNode ? computedStyle(node.parentNode) : {};
        var cached = styles.get(node); if (cached && cached.revision === revision) return cached.value;
        var document = docOf(node), sheet = sheets.get(document);
        if (!sheet || sheet.revision !== revision) {
            var rules = [], elements = document.getElementsByTagName('style');
            for (var i = 0; i < elements.length; i++) parseRules(elements.item(i).textContent || '', rules);
            rules.sort(function (a, b) { return a.specificity - b.specificity; }); sheet = {revision: revision, rules: rules}; sheets.set(document, sheet);
        }
        var result = {}, inherited = node.parentNode && node.parentNode.nodeType === 1 ? computedStyle(node.parentNode) : {};
        ['color', 'font-size', 'font-weight', 'font-family', 'text-align'].forEach(function (key) { if (inherited[key] !== undefined) result[key] = inherited[key]; });
        sheet.rules.forEach(function (rule) { if (matchesSelector(node, rule.selector)) Object.assign(result, rule.value); });
        Object.assign(result, declarations(node.getAttribute('style') || ''));styles.set(node, {revision: revision, value: result});return result;
    }
    function serialize(node) {
        var attributes = {}, children = [];
        if (node.attributes) for (var a = 0; a < node.attributes.length; a++) { var attribute = node.attributes.item(a); attributes[attribute.name] = attribute.value; }
        for (var child = node.firstChild; child; child = child.nextSibling) if (child.nodeType === 1 || child.nodeType === 3 || child.nodeType === 4) children.push(serialize(child));
        return {id: nodeID(node), type: node.nodeType, tag: node.nodeName, attributes: attributes, style: computedStyle(node), text: node.nodeType === 3 || node.nodeType === 4 ? node.data : '', children: children};
    }
    g.__ONDocumentSnapshot = function () {
        if (nodes.size > 4096 && revision % 100 === 0) nodes.forEach(function (reference, id) { if (!reference.deref()) nodes.delete(id); });
        var document = g.modal.topDocument || (selected && selected.navigationDocument.topDocument) || g.navigationDocument.topDocument;
        return {revision: revision, document: document ? serialize(document) : null, tabs: tabs.map(function (tab) { return {identifier: tab.identifier, title: tab.title || ''}; }), selectedTab: selected ? selected.identifier : null};
    };
    g.__ONDocumentRevision = function () { return revision; };
    g.__ONSetViewport = function (width, height) { if (g.Settings) g.Settings.Screen = {width: width, height: height}; changed(); };
    g.__ONDispatchDocumentEvent = function (id, type, detail) {
        var reference = nodes.get(id), node = reference && reference.deref(); if (!node) { nodes.delete(id); return false; }
        if (type === 'change' && detail && detail.value !== undefined) node.setAttribute('value', detail.value);
        return node.dispatchEvent(new Event(type, {bubbles: true, cancelable: true, detail: detail}));
    };
    g.__ONSelectTab = function (identifier) {
        var tab = tabs.filter(function (tab) { return tab.identifier === identifier; })[0];
        if (!tab) return false; g.TabBar.selectedTab = tab; return true;
    };
    g.__ONConfigureResources = function (config) {
        g.UpdatableAssets = {
            currentManifestVersion: function () { return config.version; },
            newestCachedManifestVersion: function () { return config.version; },
            loadResource: function (name) { return Object.prototype.hasOwnProperty.call(config.resources, name) ? config.resources[name] : null; }
        };
        // Document data and real native info remain separate; absent host
        // account/cloud APIs are not replaced by fabricated successful results.
        g.Device = config.device || {}; g.Settings = config.settings || {};
        g.Device.capacity = function (kind) {
            var capacities = config.deviceCapacities || {};
            return Object.prototype.hasOwnProperty.call(capacities, kind) ? capacities[kind] : undefined;
        };
        g.Settings.Restrictions = config.restrictions || {};
        var session = Object.create(null);
        function storage(persistent) {
            return {
                getItem: function (key) { key = String(key); return persistent ? ONNative.storageGet(key) : Object.prototype.hasOwnProperty.call(session, key) ? session[key] : null; },
                setItem: function (key, value) { key = String(key); value = String(value); if (persistent) ONNative.storageSet(key, value); else session[key] = value; },
                removeItem: function (key) { key = String(key); if (persistent) ONNative.storageSet(key, null); else delete session[key]; }
            };
        }
        g.localStorage = storage(true); g.sessionStorage = storage(false);
        g.itms = {
            log: function () { console.log.apply(console, arguments); },
            recordEvent: function (channel, event) { ONNative.recordEvent(channel, event); },
            flushUnreportedEvents: function () { ONNative.flushEvents(); },
            getBag: function () { return ONNative.getBag() || config.bag || null; },
            networkConnectionType: config.networkConnectionType || '',
            accountInfo: config.accountInfo || {},
            cookie: '',
            eligibilityForService: function () { return ONNative.serviceEligibility(); },
            getServiceEligibility: function (options, callback) { ONNative.requestServiceEligibility(callback); },
            playMedia: function (options, callback) {
                var items = options && options.items || [], ids = items.map(function (item) { return item.persistentID || item.metadata && item.metadata.persistentID; });
                if (!items.length) { if (callback) callback(false); return; }
                if (ids.some(function (id) { return !id; })) { ONNative.playCatalog(options, function (played) { if (callback) callback(!!played); }); return; }
                var queued = ONNative.mediaCommand(0, 10, 0, ids);
                if (queued !== 0) { if (callback) callback(false); return; }
                if (options.selectedTrackIndex !== undefined && ids[options.selectedTrackIndex]) ONNative.mediaCommand(0, 11, 0, [ids[options.selectedTrackIndex]]);
                var started = ONNative.mediaCommand(0, 0, 0, []), deadline = Date.now() + 5000;
                if (started !== 0) { if (callback) callback(false); return; }
                function confirm() {
                    var player = ONNative.mediaPlayer(0);
                    if (player && player.state === 1 && player.item && ids.indexOf(String(player.item.persistentID)) >= 0) { if (callback) callback(true); }
                    else if (Date.now() < deadline) g.setTimeout(confirm, 100);
                    else if (callback) callback(false);
                }
                confirm();
            }
        };
        Object.defineProperty(g.itms, 'cookie', {
            get: function () { return ONNative.cookieGet(); },
            set: function (value) { ONNative.cookieSet(value); }
        });
        g.MediaLibrary = {
            authorizationStatus: function () { return ONNative.mediaAuthorization(); },
            requestAuthorization: function (callback) { ONNative.requestMediaAuthorization(callback); },
            query: function (kind, grouping, filters) { return ONNative.mediaQuery(kind, grouping, filters || []); },
            player: function (kind) { return ONNative.mediaPlayer(kind || 0); },
            itemProperty: function (identifier, property) { return ONNative.mediaItemProperty(String(identifier), String(property)); },
            command: function (kind, command, value, ids) { return ONNative.mediaCommand(kind, command, value || 0, ids || []); }
        };
        g.UserInterfaceStatusController = {
            hasUserAcknowledgedWelcomeScreen: function () { return g.localStorage.getItem('UI.hasAcknowledgedWelcome') === 'true'; },
            setHasUserAcknowledgedWelcomeScreen: function (value) { g.localStorage.setItem('UI.hasAcknowledgedWelcome', !!value); },
            hasUserRequestedSubscriptionHidden: function () { return g.localStorage.getItem('UI.subscriptionHidden') === 'true'; },
            setHasUserRequestedSubscriptionHidden: function (value) { g.localStorage.setItem('UI.subscriptionHidden', !!value); },
            canShowSubscriptionContent: function () { var value = ONNative.serviceEligibility(); return !!(value && value.subscribed); },
            tabState: function () { return g.localStorage.getItem('UI.tabState') || 'undecided'; }
        };
        // Modern iOS does not expose a subscriber phone number to an ordinary
        // application. Missing carrier data remains absent, not invented.
        g.Telephony = config.telephony || {};
        g.itms.makeStoreXMLHttpRequest = function () { return new g.XMLHttpRequest(); };
        changed();
    };
    g.window = g;
    g.formatNumber = function (number) { return ONNative.formatNumber(Number(number)); };
    g.formatDate = function (date, skeleton) { return ONNative.formatDate(date, String(skeleton)); };
    var nativeViewListeners = Object.create(null);
    g.NativeViewEventRegistry = {
        addNativeViewAppearanceListener: function (kind, type, callback) {
            var key = String(kind) + ':' + String(type);
            if (!nativeViewListeners[key]) nativeViewListeners[key] = [];
            if (nativeViewListeners[key].indexOf(callback) < 0) nativeViewListeners[key].push(callback);
        },
        removeNativeViewAppearanceListener: function (kind, type, callback) {
            var key = String(kind) + ':' + String(type), list = nativeViewListeners[key] || [];
            nativeViewListeners[key] = list.filter(function (listener) { return listener !== callback; });
        }
    };
    g.__ONNativeViewAppearance = function (kind, type, view) {
        (nativeViewListeners[String(kind) + ':' + String(type)] || []).slice().forEach(function (callback) { callback(view); });
    };
    g.setTimeout = function (callback, delay) {
        if (typeof callback !== 'function') throw new TypeError('A timer callback function is required');
        return ONNative.schedule(callback, Number(delay) || 0, false, Array.prototype.slice.call(arguments, 2));
    };
    g.setInterval = function (callback, delay) {
        if (typeof callback !== 'function') throw new TypeError('A timer callback function is required');
        return ONNative.schedule(callback, Number(delay) || 0, true, Array.prototype.slice.call(arguments, 2));
    };
    g.clearTimeout = g.clearInterval = function (token) { ONNative.cancelTimer(token); };
    g.getActiveDocument = function () { return g.modal.topDocument || (selected && selected.navigationDocument.topDocument) || g.navigationDocument.topDocument; };
    function XMLHttpRequest() {
        this.readyState = 0; this.status = 0; this.response = this.responseText = ''; this.responseType = ''; this.timeout = 0;
        this._headers = {}; this._responseHeaders = {}; this._token = 0;
    }
    XMLHttpRequest.prototype._changed = function () { if (typeof this.onreadystatechange === 'function') this.onreadystatechange(); };
    XMLHttpRequest.prototype.open = function (method, url, async) {
        if (async === false) throw new Error('Synchronous native network requests are unsupported');
        this.abort(); this._method = String(method); this._url = String(url); this.readyState = 1; this._changed();
    };
    XMLHttpRequest.prototype.setRequestHeader = function (name, value) { this._headers[String(name)] = String(value); };
    XMLHttpRequest.prototype.getResponseHeader = function (name) {
        var headers = this._responseHeaders, match = Object.keys(headers).filter(function (key) { return key.toLowerCase() === String(name).toLowerCase(); })[0];
        return match ? headers[match] : null;
    };
    XMLHttpRequest.prototype.getAllResponseHeaders = function () { var h = this._responseHeaders; return Object.keys(h).map(function (key) { return key + ': ' + h[key]; }).join('\r\n'); };
    XMLHttpRequest.prototype.send = function (body) {
        if (this.readyState !== 1) throw new Error('XMLHttpRequest is not opened');
        if (['', 'text', 'json'].indexOf(this.responseType) < 0) throw new Error('Unsupported native response type: ' + this.responseType);
        var xhr = this;
        this._token = ONNative.request({method: this._method, url: this._url, headers: this._headers, body: body === undefined ? null : String(body), timeout: this.timeout}, function (result) {
            xhr._token = 0; xhr.status = result.status; xhr.responseText = result.body; xhr._responseHeaders = result.headers || {};
            xhr.response = xhr.responseType === 'json' ? (function () { try { return JSON.parse(result.body); } catch (error) { return null; } })() : result.body;
            xhr.readyState = 4; xhr._changed();
            var callback = result.error ? xhr.onerror : xhr.onload; if (typeof callback === 'function') callback.call(xhr, new Event(result.error ? 'error' : 'load'));
        });
    };
    XMLHttpRequest.prototype.abort = function () { if (this._token) ONNative.abortRequest(this._token); this._token = 0; this.readyState = 0; };
    g.XMLHttpRequest = XMLHttpRequest;
})(globalThis);
