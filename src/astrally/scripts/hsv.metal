// One thread per RGB pixel. Keep the operation order of core.textures.
#pragma clang fp contract(off)
uint i = thread_position_in_grid.x * 3;
float3 rgb = float3(pixels[i], pixels[i+1], pixels[i+2]) / 255.f;
float v = max3(rgb.r, rgb.g, rgb.b);
float d = v - min3(rgb.r, rgb.g, rgb.b);
float s = v > 0 ? d/v : 0;
float h = 0;
if (d > 0) {
    if (v == rgb.r) h = (rgb.g-rgb.b)/d + (rgb.g < rgb.b ? 6.f : 0.f);
    else if (v == rgb.g) h = (rgb.b-rgb.r)/d + 2.f;
    else h = (rgb.r-rgb.g)/d + 4.f;
}
h /= 6.f;
float3 target = float3(settings[0], settings[1], settings[2]);
float blend = settings[3];
if (tint) {
    h += (target.x-h)*blend;
    s = saturate(s+(target.y-s)*blend*1.2f);
    v = saturate(v+(target.z-v)*blend*.3f);
} else {
    h += (fract(h+target.x)-h)*blend;
    s += (saturate(s*target.y)-s)*blend;
    v += (saturate(v*target.z)-v)*blend;
}
float sector = fract(h)*6.f;
float f = fract(sector);
float p = v*(1.f-s), q = v*(1.f-s*f), t = v*(1.f-s*(1.f-f));
switch (uint(sector) % 6) {
    case 0: rgb = float3(v,t,p); break;
    case 1: rgb = float3(q,v,p); break;
    case 2: rgb = float3(p,v,t); break;
    case 3: rgb = float3(p,q,v); break;
    case 4: rgb = float3(t,p,v); break;
    default: rgb = float3(v,p,q); break;
}
uchar3 value = uchar3(saturate(rgb)*255.f);
out[i] = value.r;
out[i+1] = value.g;
out[i+2] = value.b;
