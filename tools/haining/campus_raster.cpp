// CPU splat projection with anisotropic screen-space covariance and front-to-back blending.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <limits>
#include <string>
#include <vector>
#include <array>
struct Point { float pos[3], n[3], sigma; unsigned char rgb[3]; };
struct Splat { float x,y,z,invXX,invXY,invYY; int x0,x1,y0,y1; unsigned char rgb[3]; };
struct Model { std::vector<Point> points; };
static float dot(const float *a,const float *b) { return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]; }
extern "C" void* campus_open(const char* file) {
    std::ifstream f(file,std::ios::binary);std::string s;size_t count=0;
    while(std::getline(f,s) && s!="end_header"){
        if(s.rfind("element vertex ",0)==0) count=std::stoul(s.substr(15));
    }
    if(!f || !count)return nullptr;
    auto *model=new Model();model->points.resize(count);
    float raw[17];
    for(auto &p:model->points) {
        if(!f.read(reinterpret_cast<char*>(raw),sizeof(raw))){delete model;return nullptr;}
        for(int k=0;k<3;k++){
            p.pos[k]=raw[k];p.n[k]=raw[3+k];
            p.rgb[k]=std::clamp(std::lround((raw[6+k]*.282094792f+.5f)*255.f),0l,255l);
        }
        p.sigma=std::exp(raw[10]);
    }
    return model;
}
extern "C" void campus_close(void* ptr) {delete static_cast<Model*>(ptr);}
extern "C" int campus_draw(void* ptr,const float* origin,const float* rot,
                           int w,int h,float focal,unsigned char* img) {
    const auto &model=*static_cast<Model*>(ptr);
    const float halfW=w*.5f,halfH=h*.5f;
    std::vector<Splat> projected;projected.reserve(model.points.size()/4);
    for (uint32_t k=0;k<model.points.size();++k){
        const auto &p=model.points[k];
        float d[3]={p.pos[0]-origin[0],p.pos[1]-origin[1],p.pos[2]-origin[2]};
        float z=dot(rot+6,d);
        if(z<.10f || z>4500)continue;
        float f=focal/z;float rx=dot(rot,d)/z,ry=dot(rot+3,d)/z;
        float u=focal*rx+halfW-.5f,v=focal*ry+halfH-.5f,sp=f*p.sigma;
        if(u< -4*sp-2 || v< -4*sp-2 || u>w+4*sp+2 || v>h+4*sp+2)continue;
        // Subpixel Gaussians are sampled at a deterministic density proportional to area.
        // Increase the retained covariance by the inverse density to keep surface coverage.
        if(sp<.57f){
            uint32_t hash=k+1;hash^=hash>>16;hash*=0x7feb352d;hash^=hash>>15;hash*=0x846ca68b;hash^=hash>>16;
            float keep=std::max(.025f,sp*sp/(.57f*.57f));
            if(float(hash>>8)/16777216.f>=keep)continue;
            sp/=std::sqrt(keep);
        }
        float nx=dot(rot,p.n),ny=dot(rot+3,p.n),nz=dot(rot+6,p.n);
        float px=nx-rx*nz,py=ny-ry*nz;
        float s2=sp*sp,xx=s2*(1+rx*rx-.9744f*px*px)+.22f;
        float yy=s2*(1+ry*ry-.9744f*py*py)+.22f,xy=s2*(rx*ry-.9744f*px*py);
        float det=std::max(.01f,xx*yy-xy*xy);
        float ex=2.8f*std::sqrt(xx),ey=2.8f*std::sqrt(yy);
        int x0=std::max(0,(int)std::ceil(u-ex)),x1=std::min(w-1,(int)std::floor(u+ex));
        int y0=std::max(0,(int)std::ceil(v-ey)),y1=std::min(h-1,(int)std::floor(v+ey));
        if(x0>x1 || y0>y1)continue;
        projected.push_back({u,v,z,yy/det,-2*xy/det,xx/det,x0,x1,y0,y1,{p.rgb[0],p.rgb[1],p.rgb[2]}});
    }
    std::sort(projected.begin(),projected.end(),[](const Splat &a,const Splat &b){return a.z<b.z;});
    std::vector<std::array<float,4>> pixels(w*h,{0,0,0,1});
    static const auto alpha=[](){std::array<float,1025> table{};for(int j=0;j<=1024;j++)table[j]=.972f*std::exp(-4.f*j/1024);return table;}();
    for(const auto &p:projected){
        for(int y=p.y0;y<=p.y1;++y){
            float dy=float(y)-p.y;
            for(int x=p.x0;x<=p.x1;++x){
                auto &pixel=pixels[y*w+x];
                if(pixel[3]<.005f)continue;
                float dx=float(x)-p.x,q=p.invXX*dx*dx+p.invXY*dx*dy+p.invYY*dy*dy;
                if(q>=8)continue;
                float weight=pixel[3]*alpha[std::clamp(int(q*128),0,1024)];
                for(int i=0;i<3;i++)pixel[i]+=weight*p.rgb[i];
                pixel[3]-=weight;
            }
        }
    }
    constexpr float sky[3]={210,229,242};
    for(int i=0;i<w*h;i++)for(int j=0;j<3;j++)
        img[3*i+j]=std::clamp(std::lround(pixels[i][j]+pixels[i][3]*sky[j]),0l,255l);
    return projected.size();
}
