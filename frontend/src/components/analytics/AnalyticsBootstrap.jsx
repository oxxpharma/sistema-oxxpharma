import { useEffect } from 'react';
import { useLocation } from 'react-router-dom';
import { useSiteSettings } from '../../hooks/useSiteSettings';
import { initAnalytics, trackPageView } from '../../lib/analytics';

export default function AnalyticsBootstrap() {
  const settings = useSiteSettings();
  const location = useLocation();

  useEffect(() => {
    if (settings) initAnalytics(settings);
  }, [
    settings,
    settings?.analytics_enabled,
    settings?.ga4_measurement_id,
    settings?.gtm_container_id,
    settings?.meta_pixel_id,
  ]);

  useEffect(() => {
    if (settings?.analytics_enabled) {
      trackPageView(location.pathname + location.search);
    }
  }, [location.pathname, location.search, settings?.analytics_enabled]);

  return null;
}
