"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { Loading } from "@/components/states";
import { useSession } from "@/lib/session";

/** Le dirigeant arrive sur « Assistant », le collaborateur et le prestataire sur « Demandes ». */
export default function Home() {
  const { membership } = useSession();
  const router = useRouter();
  useEffect(() => {
    router.replace(membership?.can_use_assistant ? "/assistant" : "/requests");
  }, [membership, router]);
  return <Loading />;
}
