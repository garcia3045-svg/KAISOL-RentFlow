const paths = {
  ledger: 'M5 3h14v18H5zM8 8h8m-8 4h8m-8 4h5',
  late: 'M12 7v5l3 2m6-2a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z',
  owner: 'M4 7h16v10H4zM4 10h16m-5 4h2',
  unknown: 'm12 3 9 9-9 9-9-9 9-9Zm0 5v5m0 3v.1',
  imports: 'M12 3v12m-4-4 4 4 4-4M4 15v5h16v-5',
  phone: 'M6 3H3v3c0 8 7 15 15 15h3v-4l-5-2-2 2a11 11 0 0 1-7-7l2-2-2-5Z',
  arrow: 'M5 12h14m-6-6 6 6-6 6',
  menu: 'M4 6h16M4 12h16M4 18h16',
};
export function Icon({ name }: { name: keyof typeof paths }) {
  return <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]} /></svg>;
}
export function BrandMark() {
  return <svg aria-hidden="true" width="29" height="29" viewBox="0 0 32 32" fill="none">
    <path d="M6 25V7h12a5 5 0 0 1 0 10h-6l9 8" stroke="currentColor" strokeWidth="2.7" strokeLinecap="round" strokeLinejoin="round"/>
    <path d="M15 12h12m-4-4 4 4-4 4" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round"/>
  </svg>;
}
