
// Appended to the relighting shader. Bind positions and joints use Z-up model space.
struct Influence { float4 indices, weights; };
kernel void skinMesh(const device Vertex *rest [[buffer(0)]],
                     const device Influence *binding [[buffer(1)]],
                     const device float4x4 *pose [[buffer(2)]],
                     device Vertex *out [[buffer(3)]],
                     constant float4 *u [[buffer(4)]], uint id [[thread_position_in_grid]]) {
    Influence b = binding[id];
    float4x4 m = pose[uint(b.indices.x)] * b.weights.x;
    for (int j=1;j<4;++j) m += pose[uint(b.indices[j])] * b.weights[j];
    Vertex v = rest[id];
    float3 p = ((m * float4(v.position.xyz,1)).xyz-u[2].xyz)*u[2].w;
    float3 n = (m * float4(v.normal.xyz,0)).xyz;
    v.position = float4(p.x*u[3].x,p.z*u[3].y,.5+.2*p.y,1);
    v.normal = float4(n.x,n.z,-n.y,0);
    out[id] = v;
}
