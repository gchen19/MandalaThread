% A5 / RF-EM spike (D-011) — one openEMS FDTD solve of a microstrip line ->
% S-parameters -> Touchstone, so MandalaThread's analog.rf ingest has a *real* EM
% result to type. Headless Octave; uses the openEMS interface shipped in the
% nixpkgs `openems` package (no Python bindings there).
%
% The line is a representative SiO2 (eps_r=4.1, the IHP back-end dielectric)
% microstrip sized near 50 ohm. The exact IHP SG13G2 TopMetal2 stack heights
% (um-scale oxide) are the validation follow-on if RF goes "in" (D-010 honesty);
% this run exists to prove the EM -> Touchstone -> typed-ingest plumbing.

% --- add the openEMS + CSXCAD Octave interfaces (paths passed in via OPENEMS_MPATH) ---
mpath = getenv('OPENEMS_MPATH');
if isempty(mpath)
  error('OPENEMS_MPATH not set (expects openEMS + CSXCAD share/.../matlab dirs)');
end
for d = strsplit(mpath, ':'); addpath(d{1}); end

physical_constants;            % c0, EPS0, MUE0, ...
unit = 1e-6;                   % microns

% Dimensions follow the proven openEMS MSL_Losses example so the first FDTD meshes
% reliably; the *dielectric* is SiO2 (eps_r=4.1, the IHP back-end material) and the
% width is tuned for ~50 ohm. True IHP TopMetal2 um-stack heights are the validation
% follow-on (D-010 honesty) — this run proves the EM -> Touchstone -> typed plumbing.
MSL.length    = 10000;         % line length between mesh ends (um)
MSL.port_dist = 5000;          % feed/measurement plane setback (um)
MSL.width     = 500;           % strip width (um) -> ~50 ohm over SiO2/250um
MSL.conductivity = 37e6;       % aluminium top metal (S/m)
MSL.thickness    = 3e-6;       % top-metal thickness (m)

substrate.thickness = 250;     % dielectric height (um)
substrate.epr       = 4.1;     % SiO2 (IHP back-end dielectric)

f_start = 0e9;
f_stop  = 20e9;
lambda  = c0 / f_stop;

% --- FDTD + excitation ---
FDTD = InitFDTD('endCriteria', 1e-4);
FDTD = SetGaussExcite(FDTD, 0.5*(f_start+f_stop), 0.5*(f_stop-f_start));
BC   = {'PML_8' 'PML_8' 'PML_8' 'PML_8' 'PEC' 'PML_8'};
FDTD = SetBoundaryCond(FDTD, BC);

% --- geometry + mesh ---
CSX = InitCSX();
resolution = c0/(f_stop*sqrt(substrate.epr))/unit / 20;
mesh.x = SmoothMeshLines([-MSL.length/2-MSL.port_dist 0 MSL.length/2+MSL.port_dist], resolution, 1.3, 0);
mesh.y = SmoothMeshLines2([0 MSL.width/2], resolution/6, 1.3);
mesh.y = SmoothMeshLines([-0.5*lambda/unit -mesh.y mesh.y 0.5*lambda/unit], resolution, 1.4);
mesh.z = SmoothMeshLines([linspace(0,substrate.thickness,10) 0.5*lambda/unit], resolution);
CSX = DefineRectGrid(CSX, unit, mesh);

% substrate
CSX = AddMaterial(CSX, 'oxide');
CSX = SetMaterialProperty(CSX, 'oxide', 'Epsilon', substrate.epr);
CSX = AddBox(CSX, 'oxide', 0, [mesh.x(1) mesh.y(1) 0], [mesh.x(end) mesh.y(end) substrate.thickness]);

% two MSL ports (port 1 active) + the line between the measurement planes
CSX = AddConductingSheet(CSX, 'metal', MSL.conductivity, MSL.thickness);
ps = [mesh.x(1),               -MSL.width/2, substrate.thickness];
pe = [mesh.x(1)+MSL.port_dist,  MSL.width/2, 0];
[CSX, port{1}] = AddMSLPort(CSX, 999, 1, 'metal', ps, pe, 0, [0 0 -1], ...
                            'ExcitePort', true, 'FeedShift', 10*resolution, 'MeasPlaneShift', MSL.port_dist);
ps = [mesh.x(end),               -MSL.width/2, substrate.thickness];
pe = [mesh.x(end)-MSL.port_dist,  MSL.width/2, 0];
[CSX, port{2}] = AddMSLPort(CSX, 999, 2, 'metal', ps, pe, 0, [0 0 -1], 'MeasPlaneShift', MSL.port_dist);
CSX = AddBox(CSX, 'metal', 500, ...
             [mesh.x(1)+MSL.port_dist -MSL.width/2 substrate.thickness], ...
             [mesh.x(end)-MSL.port_dist MSL.width/2 substrate.thickness]);

% --- write + run (headless; no geometry viewer) ---
Sim_Path = 'tmp';
Sim_CSX  = 'msl.xml';
[~,~,~] = rmdir(Sim_Path, 's');
mkdir(Sim_Path);
WriteOpenEMS([Sim_Path '/' Sim_CSX], FDTD, CSX);
RunOpenEMS(Sim_Path, Sim_CSX, '--engine=fastest');

% --- post-process -> S-parameters on a 50 ohm reference ---
f = linspace(f_start, f_stop, 201);
port = calcPort(port, Sim_Path, f, 'RefImpedance', 50);
s11 = port{1}.uf.ref ./ port{1}.uf.inc;
s21 = port{2}.uf.ref ./ port{1}.uf.inc;

% --- write a Touchstone .s2p (symmetric, reciprocal line: S12=S21, S22=S11) ---
fid = fopen('result.s2p', 'w');
fprintf(fid, '! openEMS FDTD microstrip (SiO2 eps_r=4.1, representative IHP top-metal)\n');
fprintf(fid, '# GHz S DB R 50\n');
for k = 1:numel(f)
  a11 = 20*log10(abs(s11(k))); p11 = angle(s11(k))*180/pi;
  a21 = 20*log10(abs(s21(k))); p21 = angle(s21(k))*180/pi;
  fprintf(fid, '%.6g  %.6f %.4f  %.6f %.4f  %.6f %.4f  %.6f %.4f\n', ...
          f(k)/1e9, a11, p11, a21, p21, a21, p21, a11, p11);
end
fclose(fid);
printf('A5 EM solve done: wrote result.s2p (%d freqs)\n', numel(f));
