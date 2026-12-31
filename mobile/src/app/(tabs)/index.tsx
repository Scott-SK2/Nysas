import { Redirect } from "expo-router";

import { useUser } from "@/lib/session";

export default function Home() {
  const { membership } = useUser();
  return <Redirect href={membership?.can_use_assistant ? "/assistant" : "/requests"} />;
}
