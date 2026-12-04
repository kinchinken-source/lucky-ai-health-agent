import {defineConfig} from '@playwright/test';
const root=process.env.LUCKY_RESEARCH_BROWSER_ROOT;
const index=process.env.LUCKY_RAG_INDEX_DIR;
if(!root?.startsWith('/tmp/lucky-evidence-planning-')||!index?.startsWith('/tmp/'))throw Error('Isolated research roots required');
export default defineConfig({testDir:'./e2e',testMatch:'research-planning.spec.ts',workers:1,retries:0,timeout:60000,
 outputDir:root+'/browser-artifacts',reporter:[['list'],['json',{outputFile:root+'/browser-results.json'}]],
 use:{baseURL:'http://127.0.0.1:5938',viewport:{width:390,height:844},trace:'retain-on-failure',screenshot:'only-on-failure',
 launchOptions:{executablePath:process.env.LUCKY_BROWSER_EXECUTABLE}},
 webServer:[
 {command:'../.venv-2/bin/python -B -m uvicorn scripts.evidence.planning_browser_app:app --app-dir .. --host 127.0.0.1 --port 19328 --no-access-log',
 url:'http://127.0.0.1:19328/api/healthcheck',reuseExistingServer:false,
 env:{PYTHONPATH:'..',LUCKY_RESEARCH_BROWSER_ROOT:root,LUCKY_SYNTHETIC:'1',LUCKY_EVIDENCE_CORE_ENABLED:'1',LUCKY_PLANNING_RESEARCH_ENABLED:'1',LUCKY_RAG_INDEX_DIR:index,HF_HUB_OFFLINE:'1',TRANSFORMERS_OFFLINE:'1'}},
 {command:'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5938 --strictPort',url:'http://127.0.0.1:5938',reuseExistingServer:false,env:{LUCKY_API_TARGET:'http://127.0.0.1:19328'}}]});
