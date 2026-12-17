#include <stdint.h>
#include <stddef.h>
#include <dispatch/dispatch.h>
typedef int64_t I;
typedef __int128 S;
typedef unsigned __int128 U;
typedef struct { const I *x,*pairs; size_t n,k,lanes,tile; U *out; } Job;
static void worker(void *p,size_t lane) {
 const Job *j=p;
 size_t lo=lane*j->k/j->lanes,hi=(lane+1)*j->k/j->lanes;
 for(size_t i=lo;i<hi;){
  const I *e=j->pairs+3*i, *a=j->x+e[0]*j->n,*b=j->x+e[1]*j->n;
  if(j->tile>=4 && i+4<=hi && e[0]==e[9]){
   const I *c=j->x+e[4]*j->n,*d=j->x+e[7]*j->n,*f=j->x+e[10]*j->n;
   S v0=0,v1=0,v2=0,v3=0;
   for(size_t t=0;t<j->n;t++){
    S y=a[t]; v0+=y*b[t];v1+=y*c[t];v2+=y*d[t];v3+=y*f[t];
   }
   j->out[e[2]]=v0;j->out[e[5]]=v1;j->out[e[8]]=v2;j->out[e[11]]=v3;i+=4;
  }else if(j->tile>=2 && i+2<=hi && e[0]==e[3]){
   const I *c=j->x+e[4]*j->n;
   S v0=0,v1=0;
   for(size_t t=0;t<j->n;t++){S y=a[t];v0+=y*b[t];v1+=y*c[t];}
   j->out[e[2]]=v0;j->out[e[5]]=v1;i+=2;
  }else{
   S v=0;for(size_t t=0;t<j->n;t++)v+=(S)a[t]*b[t];
   j->out[e[2]]=v;i++;
  }
 }
}
void trial(const I *x,const I *pairs,size_t n,size_t k,size_t lanes,size_t tile,U *out){
 Job j={x,pairs,n,k,lanes,tile,out};
 dispatch_apply_f(lanes,dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),&j,worker);
}
