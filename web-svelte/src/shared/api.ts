export class ApiClient {
  constructor(private token:()=>string,private unauthorized:()=>void){}
  async send(path:string,opts:{method?:string;body?:unknown;headers?:Record<string,string>;signal?:AbortSignal}={}):Promise<Response>{
    const headers:Record<string,string>={Authorization:'Bearer '+this.token(),...opts.headers};
    let body:BodyInit|undefined;
    if(opts.body instanceof ArrayBuffer||opts.body instanceof Blob)body=opts.body;
    else if(opts.body!==undefined){headers['Content-Type']='application/json';body=JSON.stringify(opts.body)}
    const response=await fetch(path,{method:opts.method||'GET',headers,body,signal:opts.signal,cache:'no-store'});
    if(!response.ok){let msg='Ошибка подключения';try{msg=(await response.json()).error||msg}catch{}if(response.status===401&&path!=='/api/pair')this.unauthorized();throw Error(msg)}
    return response;
  }
  async json<T>(path:string,opts:Parameters<ApiClient['send']>[1]={}):Promise<T>{return (await this.send(path,opts)).json() as Promise<T>}
}
