// Orbits of the weather satellites that still send pictures on 137 MHz (two-line elements).
// The page fetches fresh ones from CelesTrak by itself. These are the fallback when that fails.
// To update them by hand: paste new lines from https://db.satnogs.org (search for METEOR M2-4 or METEOR M2-3).
SDR.ORBITS = [
  {
    id: 59051, name: 'Meteor-M N2-4',
    line1: '1 59051U 24039A   26357.19117347 -.00000032  00000-0  53053-5 0  9991',
    line2: '2 59051  98.7301 314.3654 0006936 352.2989   7.8081 14.22446726146135'
  },
  {
    id: 57166, name: 'Meteor-M N2-3',
    line1: '1 57166U 23091A   26359.28130715 -.00000012  00000-0  13437-4 0  9998',
    line2: '2 57166  98.5839  50.0878 0003547 351.0154   9.0961 14.24058998181718'
  }
];
