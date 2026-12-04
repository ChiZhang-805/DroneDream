// CPU pinhole z-buffer. Pixel coordinates refer to pixel centers.
#include <algorithm>
#include <cmath>
#include <cstdint>

#ifdef _WIN32
#define PHOTO_API __declspec(dllexport)
#else
#define PHOTO_API
#endif

extern "C" PHOTO_API void raster(
    const float *xyz, const int32_t *faces, int count, int width, int height,
    float *depth, int32_t *ids, float *weights) {
    for (int face = 0; face < count; ++face) {
        const float *a = xyz + 3 * faces[3 * face];
        const float *b = xyz + 3 * faces[3 * face + 1];
        const float *c = xyz + 3 * faces[3 * face + 2];
        if (std::min({a[2], b[2], c[2]}) <= .01f) continue;
        float det = (b[1]-c[1])*(a[0]-c[0])+(c[0]-b[0])*(a[1]-c[1]);
        if (std::abs(det) < 1e-6f) continue;
        int x0 = static_cast<int>(std::ceil(std::max(0.f, std::min({a[0],b[0],c[0]}))));
        int x1 = static_cast<int>(std::floor(std::min(float(width-1), std::max({a[0],b[0],c[0]}))));
        int y0 = static_cast<int>(std::ceil(std::max(0.f, std::min({a[1],b[1],c[1]}))));
        int y1 = static_cast<int>(std::floor(std::min(float(height-1), std::max({a[1],b[1],c[1]}))));
        for (int y=y0; y<=y1; ++y) for (int x=x0; x<=x1; ++x) {
            float u=((b[1]-c[1])*(x-c[0])+(c[0]-b[0])*(y-c[1]))/det;
            float v=((c[1]-a[1])*(x-c[0])+(a[0]-c[0])*(y-c[1]))/det;
            float w=1-u-v;
            if (std::min({u,v,w}) < -1e-5f) continue;
            u/=a[2]; v/=b[2]; w/=c[2];
            float z=1/(u+v+w);
            int i=y*width+x;
            if (z >= depth[i]) continue;
            depth[i]=z; ids[i]=face;
            weights[2*i]=u*z; weights[2*i+1]=v*z;
        }
    }
}
