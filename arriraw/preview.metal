// The generated prefix defines Controls, the stage ids and Pictureformer functions.
// Buffers 0, 1, 3 and 4 hold controls, decoded camera records, calibrated sites
// and a reduced signed reconstruction. Raster coordinates are always (x, y).
#define PARAMS constant Controls &p [[buffer(0)]]
#define XY uint2 pos [[thread_position_in_grid]]
#define INDEX (pos.y * uint(p.width) + pos.x)

kernel void expandARRI(PARAMS, device const ushort *raw [[buffer(1)]],
                       device float *sites [[buffer(3)]], XY) {
    uint i = pos.y * uint(p.w) + pos.x;
    uint c = raw[i];
    float linear = c < 1024 ? c : ((1025u + 2u * (c & 511u)) << ((c >> 9) - 2)) - 1;
    uint k = ((pos.y & 1) * 2 + (pos.x & 1)) ^ uint(p.red);
    sites[i] = (linear - p.black[k]) * p.gain[k];
}

// Reflect once across the measured border to preserve the CFA phase.
inline float site(device const float *s, int x, int y, int w, int h) {
    x = x < 0 ? 1 : (x >= w ? w-2 : x);
    y = y < 0 ? 1 : (y >= h ? h-2 : y);
    return s[y*w+x];
}
inline float3 reconstruct(device const float *s, int x, int y, int w, int h, int red, bool edge) {
    float measured = s[y*w+x];
    int k = ((y&1)*2 + (x&1)) ^ red;
    float l = site(s,x-1,y,w,h), r = site(s,x+1,y,w,h);
    float u = site(s,x,y-1,w,h), d = site(s,x,y+1,w,h);
    float a = (l+r)*.5f, b = (u+d)*.5f;
    if (k == 1) return float3(a, measured, b);
    if (k == 2) return float3(b, measured, a);
    float diag = (site(s,x-1,y-1,w,h) + site(s,x-1,y+1,w,h)
               + site(s,x+1,y-1,w,h) + site(s,x+1,y+1,w,h)) * .25f;
    float nx = x > 0 && x < w-1 && w > 2 ? 2 : 1;
    float ny = y > 0 && y < h-1 && h > 2 ? 2 : 1;
    float g = a * (nx/(nx+ny)) + b * (ny/(nx+ny));
    if (edge && nx+ny == 4) {
        if (abs(l-r) < abs(u-d)) g = a;
        if (abs(l-r) > abs(u-d)) g = b;
    }
    return k == 0 ? float3(measured,g,diag) : float3(diag,g,measured);
}

kernel void reduceSensor(PARAMS, device const float *s [[buffer(3)]],
                         device packed_float3 *rgb [[buffer(4)]], XY) {
    int w = p.w, h = p.h, red = p.red, n = p.step;
    float3 sum = 0;
    for (int j=0; j<n; ++j) for (int i=0; i<n; ++i) {
        int x = pos.x * n + i, y = pos.y * n + j;
        if (p.tile) {
            uint k = 2 * (y*w+x);
            float4 a(s[k], s[k+1], s[k+w], s[k+w+1]);
            sum += float3(a[red], (a[red^1]+a[red^2])*.5f, a[red^3]);
        } else sum += reconstruct(s,x,y,w,h,red,p.edge != 0);
    }
    rgb[INDEX] = sum / float(n*n);
}

inline float3 matrix3(float3 x, constant float *m) {
    return float3(dot(x,float3(m[0],m[1],m[2])), dot(x,float3(m[3],m[4],m[5])),
                  dot(x,float3(m[6],m[7],m[8])));
}

kernel void exposure(PARAMS, device const packed_float3 *rgb [[buffer(4)]],
                     device packed_float3 *image [[buffer(8)]], XY) {
    float3 x = rgb[INDEX];
    if (p.stage >= S_balance) x *= float3(p.wb);
    if (p.stage >= S_normalize) x /= p.scale;
    if (p.stage >= S_response && p.responseOn) x = matrix3(x,p.response);
    if (p.stage >= S_matrix && p.matrixOn) x = matrix3(x,p.matrix);
    if (p.stage >= S_inverse && p.undo) x = matrix3(x,p.inverse);
    if (p.stage >= S_expose) x *= p.exposure;
    image[INDEX] = x;
}

inline float3 spread(float3 x, constant Controls &p) {
    float3 positive = max(x,0.f);
    float energy = dot(positive,float3(1.f/3));
    return positive * (energy/(energy+p.knee)) * float3(p.weight);
}

kernel void scatterStart(PARAMS, device const packed_float3 *image [[buffer(8)]],
                         device packed_float3 *field [[buffer(9)]], XY) {
    field[INDEX] = spread(image[INDEX],p);
}
kernel void scatterEnd(PARAMS, device packed_float3 *image [[buffer(8)]],
                       device const packed_float3 *field [[buffer(9)]], XY) {
    float3 x = image[INDEX];
    image[INDEX] = x + (float3(field[INDEX]) - spread(x,p));
}
inline float stops(float3 x) {
    x = max(0.f,x);
    return log2(max(1.e-8f,sqrt(dot(x,x)/3))/.18f);
}
kernel void contrastStart(PARAMS, device const packed_float3 *image [[buffer(8)]],
                          device packed_float3 *field [[buffer(9)]], XY) {
    field[INDEX] = float3(stops(image[INDEX]));
}
inline int reflectIndex(int i, int n) {
    int phase = (i % (2*n) + 2*n) % (2*n);
    return phase < n ? phase : 2*n-1-phase;
}
kernel void boxX(PARAMS, device const packed_float3 *a [[buffer(9)]],
                 device packed_float3 *b [[buffer(10)]], constant int &radius [[buffer(11)]], XY) {
    float3 sum = 0;
    for (int i=-radius; i<=radius; ++i)
        sum += float3(a[pos.y * uint(p.width) + reflectIndex(int(pos.x)+i,p.width)]);
    b[INDEX] = sum / float(radius*2+1);
}
kernel void boxY(PARAMS, device packed_float3 *a [[buffer(9)]],
                 device const packed_float3 *b [[buffer(10)]], constant int &radius [[buffer(11)]], XY) {
    float3 sum = 0;
    for (int i=-radius; i<=radius; ++i)
        sum += float3(b[reflectIndex(int(pos.y)+i,p.height) * uint(p.width) + pos.x]);
    a[INDEX] = sum / float(radius*2+1);
}

// Grain lives on the same phased sensor-space lattice as looks.grain.
inline float noise(uint2 ij, uint seed) {
    uint n = ij.y * 0x9E3779B1u + ij.x * 0x85EBCA77u + seed;
    n ^= n >> 16; n *= 0x7FEB352Du;
    n ^= n >> 15; n *= 0x846CA68Bu;
    n ^= n >> 16;
    return (float((n & 255) + ((n >> 8) & 255) + ((n >> 16) & 255)) - 382.5f)/128;
}

inline float3 density(float3 x, float pivot, float slope, float maximum,
                      constant Controls &p, device const float *curves, bool negative) {
    float3 t = log2(max(x,FLT_MIN)) - log2(pivot);
    float3 d;
    if (negative && p.stock) {
        float3 u = clamp((t * (slope / .6f) + 8) * 128, 0.f, 2048.f);
        for (int c=0; c<3; ++c) {
            uint i = min(2047u, uint(u[c]));
            uint k = 2049*c + i;
            d[c] = mix(curves[k],curves[k+1],u[c]-i) * maximum;
        }
    } else d = maximum / (1 + exp2(clamp(-slope*t, -36.f, 36.f)));
    d = select(d, float3(0), x <= 0);
    if (negative) d = mix(d, float3(dot(d,float3(1.f/3))), p.coupling);
    return d * float3(p.dyeGain);
}
inline float3 transmit(float3 d, constant Controls &p) {
    if (!p.overlap) return pow(10.f, -d);
    float3 a = 0;
    for (uint j=0; j<48; j+=3) {
        float3 absorb(p.absorption[j],p.absorption[j+1],p.absorption[j+2]);
        a += exp(dot(d,absorb)) * float3(p.bands[j],p.bands[j+1],p.bands[j+2]);
    }
    return saturate(a);
}
inline float3 printImage(float3 x, constant Controls &p, device const float *curves) {
    float3 d = density(x,.18f,p.neg_slope,p.neg_max,p,curves,true);
    if (p.stage == S_negative) return d;
    float3 light = transmit(d,p);
    if (p.stage == S_transmission) return light;
    light = light * float3(p.printer) + p.flash;
    if (p.stage == S_print_light) return light;
    d = density(light,.081f,p.print_slope,p.print_max,p,curves,false);
    if (p.stage == S_print_density) return d;
    d += p.retention * dot(d,float3(1.f/3));
    if (p.stage == S_retention) return d;
    float3 paper = transmit(d,p);
    if (p.stage == S_paper) return paper;
    float base = pow(10.f, -p.print_max);
    return pow(mix(p.paper_black, p.paper_white, saturate((paper-base)/(1-base))), 1.f/2.4f);
}

inline float3 finishImage(float3 x, float share, uint2 pos,
                          constant Controls &p, device const float *curves) {
    if (p.stage <= S_expose || p.stage == S_scatter) return x;
    if (p.stage == S_log)
        return select(.064795419634f*log2(max(2231.82630906769f*x+64,1.e-8f))-.295908392683f,
                      8.803033210332f*x+.158956336522f,x < -.01805699612f);
    if (p.stage == S_below_zero) return select(float3(0),float3(1),x<0);
    if (p.stage == S_local) return float3(share);
    if (p.integrate) x = Integrate(x,share,p);
    if (p.stage == S_integrate) return x;
    if (p.foot) x = Foot(x,share,p);
    if (p.stage == S_foot) return x;
    if (p.grain) {
        float2 uv = float2(pos)*p.frequency;
        uint2 ij = uint2(uv);
        float2 f = fract(uv);
        uint seed = uint(p.frameLo) | (uint(p.frameHi)<<16);
        float low = mix(noise(ij,seed),noise(ij+uint2(1,0),seed),f.x);
        float high = mix(noise(ij+uint2(0,1),seed),noise(ij+uint2(1,1),seed),f.x);
        x *= exp2(mix(low,high,f.y)*p.grain);
    }
    if (p.stage == S_grain) return x;
    if (p.output == S_dye) return printImage(x,p,curves);
    if (p.silver) x = float3(dot(float3(p.filter),x));
    if (!p.picture || p.stage == S_filtered) return x;
    x = max(x,0.f);
    if (p.output == S_ratio) {
        float peak = max(x.r,max(x.g,x.b));
        return peak == 0 ? float3(0) : Finish(float3(peak),share,p)*pow(x/peak,1.f/2.4f);
    }
    x = Finish(x,share,p);
    if (p.silver) {
        float warmth = mix(p.shadows,p.lights,x.r);
        x += x.r*(1-x.r)*warmth*float3(.56f,.04f,-.64f);
    }
    return x;
}
kernel void formImage(PARAMS, device packed_float3 *result [[buffer(5)]],
                      device uchar4 *pixels [[buffer(6)]],
                      device const float *curves [[buffer(7)]],
                      device const packed_float3 *image [[buffer(8)]],
                      device const packed_float3 *field [[buffer(9)]], XY) {
    float3 x = image[INDEX];
    float share = p.share;
    if (p.localAmount) {
        float ev = stops(x);
        float gate = .5f+.5f*tanh((ev-p.threshold)*.5f);
        share = clamp(share+p.localAmount*gate*tanh((ev-field[INDEX].x)*.5f),0.f,.5f);
    }
    float3 a = finishImage(x,share,pos,p,curves);
    result[INDEX] = a;
    float3 view = a / p.units;
    if (p.gamma) view = pow(max(view,0.f),1.f/2.4f);
    pixels[INDEX] = uchar4(uchar3(rint(saturate(view.bgr)*255.f)),255);
}
