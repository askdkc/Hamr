// Three diagnostic lights in camera space. X right, Y up, Z toward viewer.
void animate(float *u, int frame, int, int, int, bool) {
    constexpr float lights[3][3] = {{-.75f,.6f,.65f},{.8f,.3f,.55f},{.7f,.45f,-.6f}};
    for (int i=0; i<3; ++i) u[i] = lights[frame%3][i];
    u[3] = .17f; // sky fill
    u[4] = .09f; // bloom
}
