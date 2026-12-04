import {it,expect,vi,afterEach} from 'vitest';
import {webcrypto} from 'node:crypto';
import {api,configureTasks} from './api';
afterEach(()=>{configureTasks(false);vi.unstubAllGlobals();sessionStorage.clear();});
it('reuses the durable request key after losing the submission response',async()=>{
 vi.stubGlobal('crypto',webcrypto);configureTasks(true);sessionStorage.clear();let calls=0;const keys:string[]=[];
 vi.stubGlobal('fetch',vi.fn(async(path:string,options:RequestInit)=>{if(path==='/api/tasks'){keys.push(JSON.parse(String(options.body)).idempotency_key);calls++;if(calls===1)throw Error('synthetic disconnect');return new Response(JSON.stringify({id:'same-task'}),{status:202});}return new Response(JSON.stringify({state:'succeeded',result:{reply:'persisted synthetic reply'}}),{status:200});}));
 const options={method:'POST',body:JSON.stringify({message:'synthetic query'})};await expect(api('/chat',options)).rejects.toMatchObject({code:'NETWORK_ERROR'});expect(await api('/chat',options)).toEqual({reply:'persisted synthetic reply'});expect(keys).toHaveLength(2);expect(keys[0]).toBe(keys[1]);
});
