const {chromium}=require(process.env.M1_PLAYWRIGHT || 'playwright-core');
const {randomBytes}=require('node:crypto');
const path=require('node:path');
(async()=>{
 const base='http://127.0.0.1:15173';
 const creds={username:'m1ui'+randomBytes(5).toString('hex'),password:randomBytes(8).toString('hex')};
 async function api(p){const r=await fetch(base+p,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(creds)});if(!r.ok)throw Error(p+' '+r.status);return (await r.json()).data;}
 await api('/api/auth/register');const auth=await api('/api/auth/login');
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
 const page=await browser.newPage({viewport:{width:1200,height:900}});
 page.setDefaultTimeout(12000);
 await page.addInitScript(auth=>{localStorage.setItem('auth_token',auth.token);localStorage.setItem('user_info',JSON.stringify(auth.userInfo));localStorage.setItem('auth_token_expiry',String(Date.now()+3600000));},auth);
 await page.goto(base); const entry=page.getByText('做 题',{exact:true}).first();await entry.click().catch(async e=>{console.error((await page.locator('body').innerText()).slice(0,1300));throw e;});
 const button=name=>page.getByRole('button',{name,exact:true});
 const shot=name=>page.screenshot({path:path.join(__dirname,'evidence',name+'.png')});
 await button('AI 智能练习').click(); await page.getByLabel('科目').selectOption('数学');await page.getByLabel('知识点').selectOption('导数定义');await shot('01-entry');
 await button('开始智能练习').click();const options=page.locator('section button.border-2');await options.first().waitFor();
 await shot('02-bank');
 await page.setViewportSize({width:390,height:844});
 if(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth))throw Error('Mobile width overflow');
 await shot('03-mobile');await page.setViewportSize({width:1200,height:900}); await options.first().click();await button('提交答案').click();await button('下一题').waitFor();await shot('05-feedback');
 await page.reload();await entry.click().catch(async e=>{console.error((await page.locator('body').innerText()).slice(0,1300));throw e;});await button('下一题').click();
 if(process.env.M1_VERIFY_GENERATION==='1'){
    await page.getByText('根据题库知识依据生成并校验').waitFor({timeout:35000});
    await page.setViewportSize({width:1200,height:1140});
    await page.getByText('本轮选题过程').click(); await shot('04-rag-generation');
    await options.nth(1).click();await button('提交答案').click();
    await page.getByText('已答 2/5 题',{exact:false}).waitFor();await shot('08-generated-feedback');
 }else{
    await page.getByText('暂时无法生成符合要求的新题').waitFor({timeout:35000});await shot('06-fallback');
 }
 await button('结束练习').click();await page.getByText('练习已结束').waitFor();await shot('07-complete');
 console.log('PASS browser entry, bank, submit, reload, '+(process.env.M1_VERIFY_GENERATION==='1'?'real generation':'fallback')+', complete');
 }finally{await browser.close();}
})().catch(e=>{console.error(e.message);process.exitCode=1;});
