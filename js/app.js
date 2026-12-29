/* Static-only viewer. No brokers, credentials or model calls in the browser. */
(() => {
  'use strict';
  const U = window.StockGraph;
  const $ = id => document.getElementById(id);
  const ui = Object.fromEntries(['universe','search','stock','relation','fit','reload','coverage','status','graph-layout','cy','details','sources','alerts'].map(id => [id, $(id)]));
  let manifest = null, cy = null, activePath = null, graph = null, requestID = 0, controller = null;
  const baseURL = new URL('./', document.baseURI);
  const requestedRuns = new URLSearchParams(window.location.search).getAll('run');
  const savedRun = requestedRuns.length === 1 && /^[0-9a-f]{32}$/.test(requestedRuns[0]) ? requestedRuns[0] : null;
  const invalidRun = requestedRuns.length > 0 && savedRun === null;
  function element(tag, text, parent) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = String(text);
    if (parent) parent.append(node);
    return node;
  }
  function message(text, error = false) { ui.status.textContent = text; ui.status.classList.toggle('error', error); }
  function clearGraph() {
    if (cy) { cy.destroy(); cy = null; }
    graph = null; activePath = null; ui.fit.disabled = true; ui['graph-layout'].hidden = true;
    ui.details.replaceChildren(); element('h2', '詳細資訊', ui.details);
    ui.alerts.replaceChildren(); ui.alerts.hidden = true;
    $('company-insights').replaceChildren(); $('company-insights').hidden = true;
  }
  function beginRequest() {
    if (controller) controller.abort();
    controller = new AbortController();
    return {id: ++requestID, signal: controller.signal};
  }
  async function fetchJSON(path, req, sha) {
    const response = await fetch(new URL((savedRun ? `versions/${savedRun}/` : '') + path, baseURL), {signal: req.signal, cache: 'no-store', credentials: 'same-origin'});
    if (!response.ok) throw new Error(`讀取失敗（HTTP ${response.status}）`);
    const bytes = await response.arrayBuffer();
    await U.verifyBytes(bytes, sha);
    return JSON.parse(new TextDecoder().decode(bytes));
  }
  function safeLink(parent, url, label) {
    const safe = U.externalURL(url);
    if (!safe) return;
    const anchor = element('a', label, parent);
    anchor.href = safe; anchor.target = '_blank'; anchor.rel = 'noopener noreferrer'; anchor.referrerPolicy = 'no-referrer';
    parent.append(document.createTextNode(' '));
  }
  function showDailyAnalysis(summary) {
    const panel = $('daily-analysis');
    panel.hidden = true;
    panel.replaceChildren();
    if (!summary) return;

    element('h2', '盤後分析', panel);
    element('time', summary.trade_date, panel).dateTime = summary.trade_date;
    element('p', '四位數證券代號 · 比較當日未還原收盤價與開盤價。缺價排除於分母，未與前一日收盤比較。', panel).className = 'note';
    const markets = element('div', undefined, panel);
    markets.className = 'markets';
    for (const [name, counts] of [['上市', summary.twse], ['上櫃', summary.tpex]]) {
      const distribution = U.dailyDistribution(counts);
      const card = element('article', undefined, markets);
      element('h3', name, card);
      element('span', `可比較 ${distribution.total} 筆 · 缺價 ${counts.missing} 筆`, card).className = 'note';
      const bar = element('div', undefined, card);
      bar.className = 'distribution';
      bar.setAttribute('aria-hidden', 'true');
      const labels = element('dl', undefined, card);
      for (const [key, label] of [['higher','高於開盤'], ['equal','等於開盤'], ['lower','低於開盤']]) {
        const segment = element('span', undefined, bar);
        segment.className = key;
        segment.style.flexGrow = counts[key];
        const group = element('div', undefined, labels);
        element('dt', label, group).className = key;
        element('dd', distribution[key], group);
        element('dd', `${counts[key]} 筆`, group).className = 'note';
      }
    }
    const credit = element('p', `本分析整理自金融監督管理委員會證券期貨局 ${summary.trade_date.slice(0,4)} 年開放資料（政府資料開放平臺） `, panel);
    credit.className = 'note';
    safeLink(credit, 'https://data.gov.tw/dataset/11549', '盤後資訊 > 個股日成交資訊');
    safeLink(credit, 'https://data.gov.tw/dataset/11371', '上櫃股票收盤行情');
    credit.append('原始資料依');
    safeLink(credit, 'https://data.gov.tw/license', '政府資料開放授權條款第1版');
    credit.append('公開，遵守條款即可利用。提供機關未就本分析背書。');
    panel.hidden = false;
  }
  function showDetails(data) {
    ui.details.replaceChildren();
    element('h2', data.label || U.RELATIONS[data.relation] || data.relation || data.id, ui.details);
    if (data.type === 'stock' && !manifest.network) {
      const group = U.groupOf(data), badge = element('span', U.GROUPS[group], ui.details); badge.className = 'badge';
    }
    const labels = {correlation:'報酬相關係數',type:'類型',relation:'關係',score:'相似度（非報酬預測）',method:'計算方法',model_id:'模型識別',
      as_of:'關聯計算時間',universe_as_of:'名單觀察日期',available_at:'資訊可得時間',published_at:'來源時間',
      description:'說明',evidence_ids:'證據文件 ID',universe_memberships:'股票池來源與生效日期',attribution:'來源署名',
      source_url:'資料集來源',license_url:'授權條款',trade_date:'行情交易日期',observed_at:'來源觀察時間',
      registered_at:'本地首次登錄時間',raw_sha256:'原始 CSV SHA256',input_snapshot_sha256:'正規化快照 SHA256',
      open:'開盤（來源尺度）',high:'最高（來源尺度）',low:'最低（來源尺度）',close:'收盤（來源尺度）',
      volume_shares:'成交股數',turnover_raw:'成交金額（來源尺度）',trades:'成交筆數',price_basis:'價格基準',
      price_unit:'價格單位',turnover_unit:'金額單位',value:'來源報告數值',unit:'數值單位',metric:'指標',
      period_end:'資料期末日',period_type:'期間類型',acquisition:'取得方式',raw_snapshot_verified:'已比對原始快照'};
    const dl = element('dl', undefined, ui.details);
    for (const [key,value] of Object.entries(data)) {
      if (['id','label'].includes(key) || value === null || value === undefined) continue;
      element('dt', labels[key] || key, dl);
      const dd = element('dd', undefined, dl);
      if (key === 'source_url' || key === 'license_url') {
        if (U.externalURL(value)) safeLink(dd, value, value); else dd.textContent = '無安全的 HTTPS 連結';
      } else dd.textContent = typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value);
    }
  }
  function showSources() {
    ui.sources.replaceChildren();
    const items = [...(Array.isArray(manifest?.sources) ? manifest.sources : [])];
    if (graph) {
      for (const node of graph.nodes) {
        if (node.source_id || node.attribution || node.source_url) items.push(node);
        for (const membership of (Array.isArray(node.universe_memberships) ? node.universe_memberships : [])) {
          items.push({provider:membership.universe_id, source_url:membership.source_url,
            attribution:`名單日期：${membership.snapshot_date || node.universe_as_of || '未標示'}；網址是溯源，不代表公開使用權利已確認。`});
        }
      }
    }
    if (manifest?.network) {
      const line = element('p','金融監督管理委員會證券期貨局 · 政府資料開放平臺 ',ui.sources);
      safeLink(line,'https://data.gov.tw/license','政府資料開放授權條款第 1 版');
      for (const [label,ids] of [['公司基本資料',[18419,25036]],['產業分類',[20756,20757]],
        ['每日重大訊息',[18415,18418]],['月營收',[18420,56510]],['行情',[11549,11371]],
        ['綜合損益表',[91998,94853,91995,92000,91996,94852,91999,92001]]]) {
        const row=element('p',label+' ',ui.sources);
        ids.forEach(id=>catalog(row,id,String(id)));
      }
      return;
    }
    const seen = new Set();
    for (const item of items) {
      if (!item || typeof item !== 'object') continue;
      const url = item.source_url || item.url || item.dataset_url;
      const key = JSON.stringify([item.source_id || item.provider, url, item.license_url, item.attribution]);
      if (seen.has(key)) continue; seen.add(key);
      const block = element('article', undefined, ui.sources);
      element('p', item.provider || item.source_id || '資料來源', block);
      if (item.attribution) element('p', item.attribution, block);
      if (item.license_type) element('p', `授權標記：${item.license_type}`, block);
      safeLink(block, url, '來源資料集'); safeLink(block, item.license_url, '授權條款');
    }
    if (!seen.size) element('p', '這份資料未提供來源署名。舊版示範資料不視為正式金融資料。', ui.sources);
    element('p', '來源標示不取代授權審查；ETF 持股與指數成分股是不同觀察。', ui.sources);
  }
  function showAlerts() {
    ui.alerts.replaceChildren(); ui.alerts.hidden = false;
    element('h2', '研究提醒：價量與月營收分開判讀', ui.alerts);
    const report = graph?.research_alerts;
    if (!report) {
      element('p','此圖尚未計算研究提醒；不代表沒有異常。',ui.alerts); return;
    }
    element('p',`可得時間截止：${report.known_at}。門檻為可調研究設定，尚未經投資績效校準；不合併評分，不提供買賣指令。`,ui.alerts);
    const reasons = {missing_history:'歷史觀察不足',price_input_not_requested:'未提供行情資料',
      target_price_missing_at_cutoff:'截止時間前缺少指定日行情',
      mixed_source_basis_or_unverified_snapshot:'來源、價格基準不同或原始快照未驗證',
      observation_gap_exceeds_policy:'觀察日期間隔超過設定',missing_or_nonpositive_close:'收盤價缺漏或不為正數',
      zero_volume_baseline:'歷史平均成交量為零，無法計算倍數',
      missing_consecutive_months_or_latest_percentage:'最新期百分比或連續月份不足',
      percentage_unit_or_source_mismatch:'百分比單位或來源不一致',threshold_met:'達到設定門檻',
      threshold_not_met:'未達設定門檻',increasing:'年增率連續上升',decreasing:'年增率連續下降',mixed_or_flat:'非連續同方向變化'};
    for (const [category,label] of [['price_volume','價量提醒'],['monthly_revenue','月營收提醒']]) {
      const block = element('article',undefined,ui.alerts); block.dataset.alertCategory = category;
      element('h3',label,block);
      element('p',category==='price_volume' ? '比較同來源的已觀察報價，非確認連續交易日；未還原價格可能受除權息、分割等影響。' :
        '使用來源提供的年增／月增百分比；未知金額尺度不重算成長率。連續上升不等於營收為正成長。',block);
      for (const check of report.categories[category]) {
        const card=element('div',undefined,block); card.className='alert-check'; card.dataset.alertStatus=check.status;
        element('h4',`${check.title} — ${U.ALERT_STATUS[check.status]}`,card);
        element('p',`期別：${check.target_period || '未提供'}｜觀察值：${check.value ?? '無法計算'} ${{percent:'%',ratio:'倍',percentage_points:'百分點',steps:'次'}[check.unit] || check.unit}｜門檻：${check.threshold}`,card);
        element('p',reasons[check.reason] || check.reason,card);
        const details=element('details',undefined,card); element('summary','計算方法、設定與來源證據',details);
        element('p',check.formula,details);
        element('pre',JSON.stringify({baseline:check.baseline,config:report.config},null,2),details);
        for (const evidence of check.evidence) {
          const item=element('div',undefined,details); safeLink(item,evidence.source_url,'來源');
          element('pre',JSON.stringify(evidence,null,2),item);
        }
      }
    }
  }
  const catalog = (container, id, label) => safeLink(container, 'https://data.gov.tw/dataset/'+id, label);
  function openPeer(code) {
    ui.search.value = '';
    ui.universe.value = 'all';
    renderList();
    ui.stock.value = 'company:'+code;
    ui.relation.value = 'all';
    ui.stock.dispatchEvent(new Event('change'));
    $('company-insights').scrollIntoView({block:'start'});
  }
  function showCompany(net, code) {
    const panel = $('company-insights');
    const {companies, documents, days} = net, row = companies[code];
    const listed = row.market === 'twse';
    panel.replaceChildren();
    element('h2', code+' '+row.name, panel);
    element('span', (listed?'上市':'上櫃')+' · '+row.sector, panel).className='badge';
    const metrics = element('div', undefined, panel);
    metrics.className = 'metrics';
    const eps = element('div', undefined, metrics);
    element('strong', row.eps ?? '缺值', eps);
    if (row.source) catalog(eps,row.source,net.quarter+' 季報基本 EPS（原表值）');
    else element('span','未取得本期 EPS',eps);
    const sales = element('div',undefined,metrics);
    element('strong',U.yoyLabel(row),sales);
    catalog(sales,listed?18420:56510,net.month.slice(0,7)+' 營收年增率');
    const list = element('div',undefined,panel);
    list.className='peer-grid';
    function column(kind,title,subtitle) {
      const box=element('article',undefined,list);
      box.dataset.kind=kind;
      element('h3',title,box);
      element('p',subtitle,box).className='note';
      return box;
    }
    function peerButton(card,peer,metric) {
      const button=element('button',undefined,card);
      element('span',peer+' '+companies[peer].name,button);
      element('strong',metric,button);
      button.addEventListener('click',()=>openPeer(peer));
    }
    function headline(parent,doc) {
      const line=element('div',undefined,parent);
      catalog(line,companies[doc.code].market==='twse'?18415:18418,
        U.announcementLocator(doc));
      element('p',doc.title,line);
    }
    const semantic=column('semantic','公告語意相似','同主題公告主旨，取最高餘弦分數達 0.75 的前三家公司。');
    const own=U.companyHeadlines(net,code);
    if (!row.semantic.length) {
      element('p',own.length?'這批資料沒有同主題且達 0.75 的其他公司。':'這批資料沒有可比較的公司公告。',semantic);
      own.forEach(doc=>headline(semantic,doc));
    }
    row.semantic.forEach(([peer,score,i,j,topic],index)=>{
      peerButton(semantic,peer,score.toFixed(3));
      const detail=element('details',undefined,semantic);
      detail.open=index===0;
      const a=documents[i],b=documents[j];
      element('summary','共同主題 · '+topic,detail);
      headline(detail,a); headline(detail,b);
    });
    const industry=column('industry','同產業公司',net.quarter+' · 同類別按代碼列舉三家。分類無法證明供應鏈關係。');
    for (const peer of row.industry) peerButton(industry,peer,companies[peer].market==='twse'?'上市':'上櫃');
    if (!row.industry.length) element('p','未收錄其他同業。',industry);
    catalog(industry,20756,'上市分類'); catalog(industry,20757,'上櫃分類');
    const price=column('price','股價相關','依同業的開收報酬相關係數由高到低列前三名，正值同向、負值反向。');
    for (const [peer,r] of row.price) peerButton(price,peer,'r '+r.toFixed(3));
    if (!row.price.length) element('p','共同有效樣本不足或報酬無變化。',price);
    element('p',days.length+' 個觀測日 · '+days.join('、'),price).className='note';
    element('p','樣本短，極端值可能出於巧合。未還原收盤價除以開盤價減一，取 Pearson r。',price).className='note';
    catalog(price,11549,'上市行情'); catalog(price,11371,'上櫃行情');
    const foot=element('p',undefined,panel);
    foot.className='note';
    foot.append(U.announcementSample(net)+' · '+documents.length+' 則主旨 · 分數反映文字，制式公告也可能相似。選公司可切換，點圖中連線可查證據。 ');
    safeLink(foot,'https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/tree/'+net.model,
      '多語 MiniLM · '+net.model.slice(0,7));
    foot.append('資料整理自金融監督管理委員會證券期貨局開放資料。提供機關未替本分析背書。 ');
    safeLink(foot,'https://data.gov.tw/license','政府資料開放授權條款第 1 版');
    panel.hidden=false;
  }

  function configureExplorer(net) {
    document.querySelector('footer').textContent=net?
      '公告依發言時間標示，資料集可能更新。短期相關性不代表未來報酬。':
      '相似度不等於因果、股價相關性或預期報酬。正式資料使用前須完成資料品質、日期及授權審查。';
    document.body.classList.toggle('explorer',Boolean(net));
    ui.universe.parentElement.hidden=Boolean(net);
    $('stock-hint').hidden=Boolean(net);
    $('subtitle').textContent=net?'臺股研究 · 上市與上櫃公司':'臺股金融研究 · 自選代碼／雙來源股票池';
    document.querySelector('.notice').textContent=net?
      '依公開資料整理。語意相似、產業分類與短期股價相關各自計算，無法推論因果或預測報酬。':
      '公開網站的股票關聯圖使用示範資料。本站供研究使用，不提供買賣建議。';
    if (net) $('source-panel').before($('daily-analysis'));
    else document.querySelector('.toolbar').before($('daily-analysis'));
  }

  function updateRelation() {
    if (!cy || !graph) return;
    const value = ui.relation.value;
    cy.edges().forEach(edge => edge.style('display', value === 'all' || edge.data('relation') === value ? 'element' : 'none'));
  }
  async function loadGraph(entry) {
    const req = beginRequest(); clearGraph(); showSources(); message(`正在載入 ${entry.label}…`);
    try {
      const net = manifest.network;
      const data = net ? U.companyGraph(net,entry) :
        U.graph(await fetchJSON(U.graphPath(entry.path), req, entry.sha256), entry);
      if (req.id !== requestID) return;
      if (typeof window.cytoscape !== 'function') throw new Error('Cytoscape 圖譜程式未載入；請檢查網路或 CDN 存取');
      graph = data; activePath = entry.path; ui['graph-layout'].hidden = false;
      const relations = [...new Set(data.edges.map(e => e.relation))].sort();
      const oldRelation = ui.relation.value; ui.relation.replaceChildren();
      const all = element('option', '全部關聯', ui.relation); all.value = 'all';
      for (const relation of relations) { const option = element('option', U.RELATIONS[relation] || relation, ui.relation); option.value = relation; }
      ui.relation.value = relations.includes(oldRelation) ? oldRelation : 'all';
      const original = new Map([...data.nodes, ...data.edges].map(e => [e.id,e]));
      const elements = [
        ...data.nodes.map(n => ({data:{id:n.id,label:n.label || n.id,type:n.type || 'unknown'}})),
        ...data.edges.map(e => ({data:{id:e.id,source:e.source,target:e.target,relation:e.relation}}))
      ];
      const layout = net ? {name:'preset',padding:52,positions:node=>{
        if (node.id()==='stock:'+entry.stock_id) return {x:0,y:0};
        const i=data.nodes.findIndex(n=>n.id===node.id())-1;
        const angle=2*Math.PI*i/(data.nodes.length-1);
        return {x:Math.cos(angle)*205,y:Math.sin(angle)*170};
      }} : {name:'cose',animate:false,padding:40};
      cy = window.cytoscape({container:ui.cy,elements,style:[
        {selector:'node',style:{label:'data(label)','background-color':'#3986d8',color:'#e8eef7','font-size':11,'text-valign':'bottom','text-margin-y':7,width:34,height:34}},
        {selector:'node[type="stock"]',style:{'background-color':'#19b9a6',width:54,height:54,'font-weight':'bold'}},
        {selector:'node[type="news"]',style:{'background-color':'#df9a4d'}},
        {selector:'node[type="financial"]',style:{'background-color':'#986de0'}},
        {selector:'node[type="market_price"]',style:{shape:'roundrectangle','background-color':'#3986d8'}},
        {selector:'node[type="financial_metric"]',style:{shape:'diamond','background-color':'#986de0'}},
        {selector:'edge',style:{width:2,'line-color':'#6583aa','curve-style':'bezier','target-arrow-shape':'none',label:edge=>U.RELATIONS[edge.data('relation')] || edge.data('relation'),'font-size':9,color:'#9db0cc','text-rotation':'autorotate'}},
        {selector:'edge[relation="contains"]',style:{'target-arrow-shape':'triangle','target-arrow-color':'#6583aa'}},
        {selector:':selected',style:{'border-width':3,'border-color':'#fff','line-color':'#fff'}},
        ...(net ? [
          {selector:'node[id = "stock:'+entry.stock_id+'"]',style:{'background-color':'#e8b875',width:60,height:60}},
          {selector:'edge[relation = "semantic_similarity"]',style:{'line-color':'#56d4bf'}},
          {selector:'edge[relation = "price_correlation"]',style:{'line-color':'#e8b875'}}
        ] : [])
      ],layout});
      cy.on('tap','node,edge',evt => showDetails(original.get(evt.target.id())));
      ui.fit.disabled = false; updateRelation();
      const primary = data.nodes.find(n => n.id === 'stock:' + data.stock_id) || data.nodes.find(n => n.type === 'stock');
      if (primary) showDetails(primary);
      showSources();
      if (net) {
        showCompany(net,entry.ticker);
        message(entry.label+' · '+data.edges.length+' 條關聯');
        return;
      }
      showAlerts();
      const group = U.groupOf(entry), date = entry.universe_as_of || '未標示';
      message(`${entry.label}｜${U.GROUPS[group]}｜名單日期：${date}｜節點 ${data.nodes.length} · 關係 ${data.edges.length}｜產生時間：${data.generated_at || manifest.generated_at || '未標示'}`);
    } catch (error) {
      if (req.id !== requestID || error.name === 'AbortError') return;
      clearGraph(); showSources(); message(`載入失敗：${error.message}。可按「重新載入」。`, true);
    }
  }
  function renderList(force = false) {
    if (!manifest) return;
    const previous = ui.stock.value;
    const list = U.select(manifest.stocks, ui.universe.value, ui.search.value);
    ui.stock.replaceChildren();
    for (const stock of list) {
      const option = element('option', stock.label, ui.stock); option.value = stock.path;
    }
    ui.stock.disabled = !list.length;
    if (!list.length) { beginRequest(); clearGraph(); showSources(); message('沒有符合條件的股票；請調整股票池或搜尋文字。'); return; }
    if (list.some(s => s.path === previous)) ui.stock.value = previous;
    const entry = list.find(s => s.path === ui.stock.value) || list[0];
    if (force || activePath !== entry.path) loadGraph(entry);
  }
  async function loadManifest() {
    const req = beginRequest(); clearGraph(); manifest = null; ui.stock.replaceChildren(); ui.stock.disabled = true;
    showDailyAnalysis();
    configureExplorer(null);
    ui.coverage.textContent = ''; ui.sources.replaceChildren(); message('正在載入股票索引…');
    try {
      const result = U.manifest(await fetchJSON('data/manifest.json', req));
      if (req.id !== requestID) return;
      if (result.network) {
        result.stocks = U.companyEntries(result.network,result.daily_analysis?.trade_date);
      }
      manifest = result;
      configureExplorer(result.network);
      showDailyAnalysis(result.daily_analysis);
      const counts = U.counts(result.stocks), previous = ui.universe.value; ui.universe.replaceChildren();
      for (const [value,label] of Object.entries(U.MODES)) { const option = element('option', `${label}（${counts[value]}）`, ui.universe); option.value = value; }
      ui.universe.value = Object.hasOwn(U.MODES, previous) ? previous : 'all';
      const dates = [...new Set(result.stocks.map(s => s.universe_as_of).filter(Boolean))].sort();
      ui.coverage.textContent = `已匯出主圖 ${counts.all} 檔｜臺灣50 ${counts.tw50} · 009816 ${counts.etf_009816} · 重疊 ${counts.both} · 未標示 ${counts.unknown}｜觀察日期：${dates.join('、') || '未標示'}${dates.length > 1 ? '（混合日期，不視為單一當日名單）' : ''}`;
      if (result.network) {
        ui.universe.value='all';
        ui.coverage.textContent=result.network.as_of+' · '+counts.all+' 家公司 · '+
          U.networkCoverage(result.network)+' 家有相似公告 · 依代碼或名稱搜尋';
      }
      showSources(); renderList(true);
    } catch (error) {
      if (req.id !== requestID || error.name === 'AbortError') return;
      message(`索引載入失敗：${error.message}。可按「重新載入」。`, true);
    }
  }
  ui.stock.addEventListener('change', () => { const entry = manifest?.stocks.find(s => s.path === ui.stock.value); if (entry) loadGraph(entry); });
  ui.universe.addEventListener('change', () => renderList());
  ui.search.addEventListener('input', () => renderList());
  ui.relation.addEventListener('change', updateRelation);
  function fitView() { if (cy && !ui['graph-layout'].hidden) { cy.resize(); cy.fit(undefined,35); } }
  ui.fit.addEventListener('click', fitView);
  let resizeFrame = null;
  function resized() {
    if (resizeFrame !== null) cancelAnimationFrame(resizeFrame);
    resizeFrame = requestAnimationFrame(() => { resizeFrame = null; fitView(); });
  }
  if (typeof ResizeObserver === 'function') new ResizeObserver(resized).observe(ui.cy);
  else window.addEventListener('resize', resized);
  ui.reload.addEventListener('click', () => { if (!invalidRun) loadManifest(); });
  if (savedRun) {
    const banner = element('p', `已儲存研究版本 ${savedRun.slice(0,8)}；不是即時資料。`, document.querySelector('header'));
    const link = element('a', '返回本機研究歷史', banner); link.href = 'history.html';
  }
  if (invalidRun) message('研究版本識別碼錯誤；沒有載入任何資料。', true);
  else if (!U) message('介面程式未完整載入，請重新載入頁面。', true); else loadManifest();
})();
