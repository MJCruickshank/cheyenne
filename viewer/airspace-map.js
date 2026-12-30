function extent(geometry) {
  const limits = [180,90,-180,-90];
  function point(xy) {
    if (!Array.isArray(xy) || xy.length !== 2) return false;
    const [x,y] = xy;
    if (!Number.isFinite(x) || !Number.isFinite(y) || Math.abs(x) > 180 || Math.abs(y) > 90) return false;
    limits[0] = Math.min(limits[0],x);
    limits[1] = Math.min(limits[1],y);
    limits[2] = Math.max(limits[2],x);
    limits[3] = Math.max(limits[3],y);
    return true;
  }
  const many = (items,test) => Array.isArray(items) && items.length > 0 && items.every(test);
  const line = coords => many(coords,point) && coords.length >= 2 &&
    coords.every((xy,i) => !i || Math.abs(xy[0]-coords[i-1][0]) <= 180);
  const ring = coords => line(coords) && coords.length >= 4 &&
    coords[0][0] === coords.at(-1)[0] && coords[0][1] === coords.at(-1)[1];
  const polygon = coords => many(coords,ring);
  const coords = geometry?.coordinates;
  switch (geometry?.type) {
    case 'Point': return point(coords) && limits;
    case 'LineString': return line(coords) && limits;
    case 'MultiLineString': return many(coords,line) && limits;
    case 'Polygon': return polygon(coords) && limits;
    case 'MultiPolygon': return many(coords,polygon) && limits;
    default: return null;
  }
}

export function noticeBounds(notice) {
  const limits = extent(notice?.geometry);
  if (!limits) return null;
  const [w,s,e,n] = limits;
  const dx = Math.max((e-w)*0.1,0.06), dy = Math.max((n-s)*0.1,0.06);
  return [Math.max(-180,w-dx),Math.max(-90,s-dy),Math.min(180,e+dx),Math.min(90,n+dy)];
}

export function noticeFeatures(rows,selectedId) {
  const features = [];
  for (const {id,title,number,geometry,status,sector,whole_fir} of rows) {
    const current = ['active','scheduled'].includes(status);
    if ((!sector && !current) || !extent(geometry)) continue;
    const reference = !!sector && (!current || whole_fir !== sector.code);
    const selected = id === selectedId;
    const scheduled = status === 'scheduled';
    const color = reference ? '#aec3d5' : selected ? '#fff1aa' : scheduled ? '#c1abff' : sector ? '#ff786f' : '#ffae57';
    const properties = {id,color,selected,scheduled,reference,sector:!!sector,label:[number,title].filter(Boolean).join(' / ')};
    const shape = reference ? {type:'MultiLineString',coordinates:geometry.type === 'Polygon' ?
      geometry.coordinates : geometry.coordinates.flat()} : geometry;
    features.push({type:'Feature',geometry:shape,properties});
  }
  features.sort((a,b) => Number(a.properties.selected)-Number(b.properties.selected));
  return {type:'FeatureCollection',features};
}

export function noticeLayers() {
  const source = 'airspace';
  const color = ['get','color'];
  const selected = ['get','selected'];
  const sector = ['get','sector'];
  const line = {'line-color':color,'line-width':['case',selected,3,sector,2.5,2]};
  return [
    {id:'notice-fill',source,type:'fill',filter:['==',['geometry-type'],'Polygon'],
      paint:{'fill-color':color,'fill-opacity':['case',selected,0.27,sector,0.18,0.12]}},
    {id:'notice-active',source,type:'line',filter:['all',['==',['get','scheduled'],false],['==',sector,false]],paint:line},
    {id:'notice-reference',source,type:'line',filter:['==',['get','reference'],true],
      paint:{...line,'line-width':1.5,'line-dasharray':[2,3]}},
    {id:'notice-scheduled',source,type:'line',filter:['all',['==',['get','reference'],false],
      ['any',['==',['get','scheduled'],true],['==',sector,true]]],
      paint:{...line,'line-dasharray':[3,2]}},
    {id:'notice-point',source,type:'circle',filter:['==',['geometry-type'],'Point'],
      paint:{'circle-color':color,'circle-radius':['case',selected,8,6],
        'circle-stroke-color':'#14212c','circle-stroke-width':2}}
  ];
}
