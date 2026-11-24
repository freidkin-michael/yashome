  // ---- registration: the scene for others, the tab, the settings page, the help ----
  window.MapScene = {render: (box, opts) => render(box, {...opts, readonly: true})};

  // Settings -> Home map: the editing tools always, and the switch that puts them on the map tab as well
  const renderSettings = async box => {
    box.innerHTML = `<label class="bindcaption" style="display:flex;gap:8px;align-items:center;margin-bottom:8px"><input type="checkbox" id="map-tab-edit"> ${esc(i18n('Editing tools on the map tab too'))}</label>
      <label class="bindcaption" style="display:flex;gap:8px;align-items:center;margin-bottom:8px"><input type="checkbox" id="map-cluster-hint"> ${esc(i18n('Explain the numbered badges'))}</label>
      <label class="bindcaption" style="display:flex;gap:8px;align-items:center;margin-bottom:8px"><input type="checkbox" id="map-zoom-detail"> ${esc(i18n('Names and values only when zoomed in'))}</label><div id="map-page"></div>`;
    const prefs = await Home.api('/api/map/prefs').catch(() => ({}));           // asked once; the page below reuses it
    for(const [id, key, dflt] of [['map-tab-edit', 'tab_edit', false], ['map-cluster-hint', 'cluster_hint', true], ['map-zoom-detail', 'zoom_detail', true]]){
      const cb = box.querySelector('#' + id);
      cb.checked = prefs[key] === undefined ? dflt : !!prefs[key];
      cb.onchange = async () => {                                                // sent as JSON: a text body is no object to the house (422)
        try { await Home.api('/api/map/prefs', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({[key]: cb.checked})}); prefs[key] = cb.checked; if(relayout) relayout(); if(redraw) redraw(); }
        catch(e){ cb.checked = !cb.checked; alert(e.message || e); }
      };
    }
    return render(box.querySelector('#map-page'), {editing: true, prefs});
  };

  HomePlugins.register({
    onReload: [probe, loadParts],
    hides: [d => partOf.has(d.id)],                    // a part is shown inside its primary
    modalSections: [{match: d => (parts[d.id] || []).length > 0, html: d => `<section style="margin:12px 0"><div class="bindcaption">${esc(i18n('Remote control (IR)'))}</div><div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:6px">
        ${parts[d.id].map(id => `<button class="dlg-btn" data-part="${esc(id)}">${esc(showName(((Home.devices().find(x => x.id === id)) || {name: id}).name))}</button>`).join('')}</div></section>`,
      wire: box => box.querySelectorAll('[data-part]').forEach(b => { b.onclick = () => Home.openDevice(b.dataset.part); })}],
    onState: [() => { if(redraw) redraw(); }],
    settings: [{subject: 'rooms', title: 'Home map', render: renderSettings}],    // Settings -> Home map: the editor, the page itself
    tabs: [{id: 'map', label: 'Home map', after: 'fav', row: 'places', render, visible: () => owner}],
    // the help sheet and the header's dragged "?" (README "Help")
    help: [
      {id: 'map.fit', screen: 'tab:p:map', sel: '[data-m="fit"]', title: 'Fit the plan', text: 'Fits the whole plan into the window.'},
      {id: 'map.find', screen: 'settings:rooms', sel: '[data-m="find"]', title: 'Find on the map', text: 'A thing on the plan: the map zooms to it, makes it pulse and offers Move.'},
      {id: 'map.left', screen: 'settings:rooms', sel: '[data-m="left"]', title: 'Left to place', text: 'The things not on the plan yet: pick one, then tap its spot.'},
      {id: 'map.more', screen: 'tab:p:map', sel: '[data-m="more"]', title: 'More', text: 'On a narrow screen: the rest of the bar\'s buttons.'},
      {id: 'map.newroom', screen: 'settings:rooms', sel: '[data-m="newroom"]', title: 'New room',
       text: 'Makes a room with a small outline in the middle of the plan; drag its corners to the walls. A long press on the plan does the same at that spot.'},
      {id: 'map.live', screen: 'tab:p:map', sel: '[data-m="live"]', title: 'State', text: 'Shows on the icons what is on, the readings and what is offline; kept in this browser.'},
      {id: 'map.legend', screen: 'tab:p:map', sel: '[data-m="legend"]', title: 'Legend', text: 'What each icon means.'},
      {id: 'map.wires', screen: 'tab:p:map', sel: '[data-m="wires"]', title: 'Wires', text: 'Wires: from a switch, socket or controller to what it feeds. Kept in this browser.'},
      {id: 'map.radio', screen: 'tab:p:map', sel: '[data-m="radio"]', title: 'IR', text: 'Dashed: IR from a blaster to what it drives. Kept in this browser.'},
      {id: 'map.underlay', screen: 'settings:rooms', sel: '[data-m="underlay"]', title: 'Plan of the flat', text: 'A photo or a drawing of the flat under the rooms, to draw them along it.'},
      {id: 'map.walltool', screen: 'settings:rooms', sel: '[data-m="walltool"]', title: 'Walls', text: 'Walls inside rooms: tap, tap - a new wall; a tap on a wall removes it.'},
      {id: 'map.optool', screen: 'settings:rooms', sel: '[data-m="optool"]', title: 'Openings', text: 'Doors and windows: draw one along a wall; a tap on one changes it.'},
      {id: 'map.tabedit', screen: 'settings:rooms', sel: '#map-tab-edit', at: 'label', title: 'Editing tools on the map tab too', text: 'Off: the map tab only shows the plan and the tools are here. On: the same tools are on the tab as well.'},
      {id: 'map.clusterhint', screen: 'settings:rooms', sel: '#map-cluster-hint', at: 'label', title: 'Explain the numbered badges', text: 'On: the legend and a small caption on the map say that a blue number is a group of devices, and a tap opens it. Off: the badges show no caption.'},
      {id: 'map.zoomdetail', screen: 'settings:rooms', sel: '#map-zoom-detail', at: 'label', title: 'Names and values only when zoomed in', text: 'On: device names and readings appear once the icons are big enough to read. Off: they are always drawn, which can crowd a small screen.'},
      {id: 'plan.file', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-u="file"]', title: 'Plan file', text: 'PNG, JPG or SVG up to 8 MB.'},
      {id: 'plan.show', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-u="show"]', title: 'Show the plan', text: 'The plan under the rooms on or off.'},
      {id: 'plan.opacity', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-u="opacity"]', title: 'Opacity, %', text: 'How much of the plan shows through.'},
      {id: 'plan.size', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-u="size"]', title: 'Size, % of the map', text: 'The plan\'s width against the map\'s.'},
      {id: 'plan.rot', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-u="rot"]', title: 'Turn, degrees', text: 'Turns the plan to lie along the rooms.'},
      {id: 'plan.move', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-u="move"]', title: 'Move it', text: 'Drag the plan to its place, then Done.'},
      {id: 'plan.del', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-u="del"]', title: 'Remove the plan', text: 'Takes the plan away; the rooms stay.'},
      {id: 'plan.tidy', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-u="tidy"]', title: 'Join neighbour walls', text: 'Rooms drawn each on its side of a wall get one shared edge: one wall line instead of two.'},
      {id: 'plan.done', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-b="uldone"]', title: 'Done', text: 'The plan stays where you put it.'},
      {id: 'walls.undo', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-b="wundo"]', title: 'Undo', text: 'Takes back the last wall or opening change.'},
      {id: 'walls.redo', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-b="wredo"]', title: 'Redo', text: 'Puts back what Undo took.'},
      {id: 'walls.done', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-b="wdone"]', title: 'Done', text: 'Ends the Walls or Openings tool.'},
      {id: 'outline.undo', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-b="eundo"]', title: 'Undo', text: 'Takes back the last change of the outline.'},
      {id: 'outline.redo', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-b="eredo"]', title: 'Redo', text: 'Puts back what Undo took.'},
      {id: 'outline.done', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-b="edone"]', title: 'Done', text: 'Keeps the new outline of the room.'},
      {id: 'outline.cancel', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-b="ecancel"]', title: 'Cancel', text: 'The room keeps its old outline.'},
      {id: 'path.done', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-b="done"]', title: 'Done', text: 'Ends the strip\'s path.'},
      {id: 'path.undo', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-b="undo"]', title: 'Undo the last point', text: 'Takes back the last point of the path.'},
      {id: 'path.straight', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-b="straight"]', title: 'Straight', text: 'The strip runs in straight lines between the points.'},
      {id: 'path.smooth', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-b="smooth"]', title: 'Smooth', text: 'The strip runs in a smooth curve through the points.'},
      {id: 'path.cancel', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-b="cancel"]', title: 'Cancel', text: 'Drops the path being drawn.'},
      {id: 'sheet.close', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="close"]', title: 'Close', text: 'Closes this window.'},
      {id: 'room.name', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="zname"]', title: 'Room name', text: 'The room\'s name on the map and on the dashboard.'},
      {id: 'room.rename', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="rename"]', title: 'Rename', text: 'Saves the new name.'},
      {id: 'room.merge', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="merge"]', title: 'Merge with...', text: 'Gives this outline the name of another room: one name = one room.'},
      {id: 'room.shape', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="shape"]', title: 'Change the outline', text: 'Drag the points; a + adds one; a double click deletes one.'},
      {id: 'room.sensors', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="sensors"]', title: 'Thermometer...', text: 'Which thermometer and hygrometer the room shows, Ask answers with and an AC set to the room reads: Auto, or one by hand.'},
      {id: 'sheet.del', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="del"]', title: 'Delete', text: 'Deletes this room, or this door or window.'},
      {id: 'wall.del', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="delwall"]', title: 'Remove the wall', text: 'Takes this wall away.'},
      {id: 'opening.window', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="kind-window"]', title: 'Window', text: 'This opening is a window.'},
      {id: 'opening.door', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="kind-door"]', title: 'Door', text: 'This opening is a door.'},
      {id: 'opening.slide', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="open-slide"]', title: 'Sliding', text: 'It slides along the wall.'},
      {id: 'opening.left', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="open-left"]', title: 'To the left', text: 'It opens to the left.'},
      {id: 'opening.right', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="open-right"]', title: 'To the right', text: 'It opens to the right.'},
      {id: 'opening.side', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="side"]', title: 'The other way', text: 'It opens to the other side of the wall.'},
      {id: 'opening.width', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="width"]', title: 'Width', text: 'How wide the door or window is, in the units of the plan; it stays on its wall.'},
      {id: 'opening.apply', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="apply"]', title: 'Apply', text: 'Saves the changes of the door or window; the sheet stays open.'},
      {id: 'opening.exit', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="exit"]', title: 'Exit', text: 'Closes the sheet; with changes not applied it asks first: Save, Don\'t save or Cancel.'},
      {id: 'newroom.name', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="rname"]', title: 'Name', text: 'The new room\'s name.'},
      {id: 'newroom.ok', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="rok"]', title: 'Create', text: 'Makes the new room here.'},
      {id: 'list.find', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="find"]', title: 'Search by name or room', text: 'Narrows the list as you type.'},
      {id: 'spot.new', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="new"]', title: 'New load', text: 'A lamp, a socket or another load here: something a switch feeds.'},
      {id: 'spot.zone', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="zone"]', title: 'Zone', text: 'The room this spot is in: its name, outline, merge.'},
      {id: 'load.type', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="type"]', title: 'Type', text: 'What kind of load it is: its icon.'},
      {id: 'load.name', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="name"]', title: 'Name', text: 'The load\'s name on the map.'},
      {id: 'load.ok', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="ok"]', title: 'Add', text: 'Puts the new load on the map.'},
      {id: 'drives.chan', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="chan"]', title: 'Which key', text: 'The key of the switch that feeds it.'},
      {id: 'drives.pick', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="pick"]', title: 'Pick a lamp on the plan', text: 'Then tap the lamp this key turns on: a wire from the key to it.'},
      {id: 'drives.name', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="lname"]', title: 'Name', text: 'The name of a new lamp.'},
      {id: 'drives.newlamp', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="newlamp"]', title: 'New lamp here', text: 'A new lamp beside the switch, fed by this key.'},
      {id: 'item.switch', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-ctl]', title: 'On / off', text: 'Switches this channel now.'},
      {id: 'item.unlink', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-unlink]', title: 'Unlink', text: 'Removes this wire: the switch no longer feeds this load.'},
      {id: 'item.link', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="link"]', title: 'Link', text: 'Pick the switch that feeds this load: a wire to it.'},
      {id: 'item.drives', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="drives"]', title: 'What it turns on', text: 'Picks or adds the lamps this switch feeds.'},
      {id: 'strip.edit', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="edit"]', title: 'Edit the path', text: 'Tap the strip\'s points again.'},
      {id: 'strip.drop', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="drop"]', title: 'Remove the last point', text: 'The strip ends one point earlier.'},
      {id: 'strip.straight', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="straight"]', title: 'Straight', text: 'The strip runs in straight lines.'},
      {id: 'strip.smooth', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="smooth"]', title: 'Smooth', text: 'The strip runs in a smooth curve.'},
      {id: 'item.move', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="move"]', title: 'Move', text: 'Loads only: then tap its new spot.'},
      {id: 'item.card', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="card"]', title: 'Open its card', text: 'Opens the settings card of this device.'},
      {id: 'item.remove', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="remove"]', title: 'Remove', text: 'Takes it off the map, with its wires.'},
      {id: 'link.all', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="all"]', title: 'Whole strip', text: 'The key feeds the whole strip.'},
      {id: 'link.part', screen: 'map-sheet', screenName: 'Home map: windows and tools', sel: '[data-s="part"]', title: 'Part of the strip', text: 'Then tap the first and the last point of the part it feeds.'},
      {id: 'map.part', screen: 'device', sel: '#md [data-part]', title: 'Remote control (IR)', text: 'The devices joined to this one on the map (its IR remote): a tap opens one.'},
    ],
  });
})();
