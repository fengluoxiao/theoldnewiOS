/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
/* Local library document provider for the media client context. All media,
 * permission and playback states come from public native MediaPlayer APIs.
 * Store/cloud documents remain owned by the original application script.
 */
(function (g) {
    'use strict';
    function element(document, tag, text, attributes) {
        var result = document.createElement(tag);
        Object.keys(attributes || {}).forEach(function (key) { result.setAttribute(key, String(attributes[key])); });
        if (text !== undefined && text !== null) result.appendChild(document.createTextNode(String(text)));
        return result;
    }
    function localization() {
        if (g.iTSLocalization && g.iTSLocalization._strings && Object.keys(g.iTSLocalization._strings).length) return g.iTSLocalization._strings;
        var resources = ONConfiguration.resources, language = (Settings.language || 'en').toLowerCase();
        var candidates = [language, language.split('-').slice(0, 2).join('-'), language.split('-')[0], 'en-us'];
        for (var i = 0; i < candidates.length; i++) { var text = resources[candidates[i] + '.json']; if (text) { try { return JSON.parse(text); } catch (error) { console.error(error); } } }
        return {};
    }
    var strings, tabs;
    function title(key, fallback) { return strings[key] || fallback; }
    function button(document, text, callback) {
        var control = element(document, 'button', text); control.addEventListener('select', callback); return control;
    }
    function makeDocument(name) {
        var document = new DOMParser().parseFromString('<document><stack/></document>', 'text/xml');
        var stack = document.documentElement.firstChild;
        stack.appendChild(element(document, 'title', name));
        var navigation = element(document, 'row');
        tabs.forEach(function (tab) { navigation.appendChild(button(document, tab.title, function () { TabBar.selectedTab = tab; })); });
        navigation.appendChild(button(document, 'Now Playing', nowPlaying));
        stack.appendChild(navigation);
        return {document: document, body: stack};
    }
    function replace(tab, document) {
        var old = tab.navigationDocument.topDocument;
        if (old) tab.navigationDocument.replaceDocument(document, old); else tab.navigationDocument.pushDocument(document);
    }
    function showFailure(body, error) { body.appendChild(element(body.ownerDocument, 'description', String(error))); }
    function play(items, selected, body) {
        var ids = items.map(function (item) { return String(item.persistentID); });
        var status = MediaLibrary.command(0, 10, 0, ids);
        if (status === 0) status = MediaLibrary.command(0, 11, 0, [ids[selected]]);
        if (status === 0) status = MediaLibrary.command(0, 0, 0, []);
        if (status !== 0) { showFailure(body, 'Native player command failed (' + status + ').'); return; }
        nowPlaying();
    }
    function permissionView(tab, status) {
        var view = makeDocument(tab.title), document = view.document;
        view.body.appendChild(element(document, 'description', status === 0 ? 'Music library access requires your permission.' : 'Music library access is not authorized.'));
        view.body.appendChild(button(document, status === 0 ? 'Allow Music Access' : 'Open Settings', function () {
            if (status === 0) MediaLibrary.requestAuthorization(function () { populate(tab); });
            else ONNative.openAppSettings();
        }));
        replace(tab, document);
    }
    function trackList(tab, items, name, offset) {
        var view = makeDocument(name), document = view.document, pageSize = 50;
        if (!items.length) view.body.appendChild(element(document, 'description', 'No media items in this collection.'));
        items.slice(offset, offset + pageSize).forEach(function (item, localIndex) {
            var text = item.title || 'Unknown Title'; if (item.artist) text += ' — ' + item.artist;
            view.body.appendChild(button(document, text, function () { play(items, offset + localIndex, view.body); }));
        });
        if (offset > 0) view.body.appendChild(button(document, 'Previous', function () { trackList(tab, items, name, Math.max(0, offset - pageSize)); }));
        if (offset + pageSize < items.length) view.body.appendChild(button(document, 'Next', function () { trackList(tab, items, name, offset + pageSize); }));
        replace(tab, document);
    }
    function populate(tab) {
        var status = MediaLibrary.authorizationStatus(); if (status !== 3) { permissionView(tab, status); return; }
        var response = MediaLibrary.query(tab.queryKind, -1, []);
        if (!response || response.error) {
            var failed = makeDocument(tab.title); showFailure(failed.body, response && response.error || 'The native media library is unavailable.'); replace(tab, failed.document); return;
        }
        if (tab.queryKind !== 3) {
            if (!response.items) { var absent = makeDocument(tab.title); showFailure(absent.body, 'The native query returned no item list.'); replace(tab, absent.document); return; }
            trackList(tab, response.items, tab.title, 0); return;
        }
        var view = makeDocument(tab.title), groups = response.collections;
        if (!groups) { showFailure(view.body, 'The native query returned no collection list.'); replace(tab, view.document); return; }
        if (!groups.length) view.body.appendChild(element(view.document, 'description', 'No playlists in the native media library.'));
        groups.forEach(function (group) { view.body.appendChild(button(view.document, group.name || 'Playlist', function () {
            if (!group.items) { var failed = makeDocument(group.name || tab.title); showFailure(failed.body, 'The native collection returned no item list.'); replace(tab, failed.document); return; }
            trackList(tab, group.items, group.name || tab.title, 0);
        })); });
        replace(tab, view.document);
    }
    function nowPlaying() {
        var view = makeDocument('Now Playing'), document = view.document;
        var song = element(document, 'title'), artist = element(document, 'subtitle'), state = element(document, 'description'), artwork = element(document, 'img', null, {height: '200'});
        view.body.appendChild(artwork); view.body.appendChild(song); view.body.appendChild(artist); view.body.appendChild(state);
        function update() {
            var player = MediaLibrary.player(0);
            if (!player || player.error) { state.textContent = player && player.error || 'Native player unavailable'; return; }
            song.textContent = player.item && player.item.title || 'Nothing Playing';
            artist.textContent = player.item && player.item.artist || '';
            var artworkSource = player.item && player.item._artworkBounds ? 'media-artwork://' + player.item.persistentID : '';
            if (artwork.getAttribute('src') !== artworkSource) artwork.setAttribute('src', artworkSource);
            var seconds = Math.max(0, Math.floor(player.time || 0));
            state.textContent = ['Stopped', 'Playing', 'Paused', 'Interrupted', 'Seeking Forward', 'Seeking Backward'][player.state] + ' · ' + Math.floor(seconds / 60) + ':' + ('0' + seconds % 60).slice(-2);
        }
        [['Previous', 4], ['Play', 0], ['Pause', 1], ['Next', 3]].forEach(function (action) {
            view.body.appendChild(button(document, action[0], function () { var status = MediaLibrary.command(0, action[1], 0, []); if (status !== 0) showFailure(view.body, 'Native player command failed (' + status + ').'); update(); }));
        });
        view.body.appendChild(button(document, 'Done', function () { modal.popDocument(); }));
        update(); var timer = setInterval(update, 1000);
        document.addEventListener('unload', function () { clearInterval(timer); }); modal.pushDocument(document);
    }
    g.__ONInstallMediaLibraryDocuments = function () {
        strings = localization();
        tabs = [{identifier: 'my_music', title: title('FUSE.NavBar.MyMusic', 'My Music'), queryKind: 0},
                {identifier: 'playlists', title: title('FUSE.Profile.Playlists', 'Playlists'), queryKind: 3}];
        TabBar.tabs = tabs;
        tabs.forEach(populate); TabBar.selectedTab = tabs[0];
        g.NowPlayingController = {presentNowPlayingView: nowPlaying};
    };
})(globalThis);
